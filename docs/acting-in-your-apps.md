[Arty](../README.md) / [Docs](README.md)

# Email, Starfire Calendar and Starfire Drive: Arty Acting for You

Arty can send and answer email, add, move and cancel events in your own Starfire Calendar app, and save or share files in
your own Starfire Drive app. It never does any of these by itself: each one shows you exactly what will happen first and
waits for your yes.

It does all of this through the browser on its own desktop, where you sign in once. Arty never sees or stores your
passwords, and the sign-ins never leave that browser.

## What It Can Do

| Tool | What it does | Asks first? |
|---|---|---|
| `workspace__gmail_unread`, `workspace__gmail_search`, `workspace__gmail_read` | Read your Gmail. | No |
| `email_send` | Sends an email from your Gmail. | Yes |
| `email_reply` | Replies to one email Arty read (the Gmail search and number it used). | Yes |
| `email_inbox`, `email_read`, `email_draft` | List, read and draft through the optional mailbox settings (below). | No |
| `calendar_app_events` | Lists the events in your Starfire Calendar app, each with a short #reference. | No |
| `calendar_app_add` | Adds an event. | Yes |
| `calendar_app_move` | Moves an event to a new time. | Yes |
| `calendar_app_cancel` | Cancels (deletes) an event. | Yes |
| `drive_save` | Saves a file you attached, a file Arty made, or text Arty wrote into your Starfire Drive app. | Yes |
| `drive_share` | Makes a share link for a file in your Starfire Drive app. | Yes |
| `undo_app_action` | Undoes the last Starfire Calendar or Starfire Drive change from the last two hours. | Yes |
| `tasks_today`, `tasks_add` | Lists what is due or overdue in your Starfire Tasks app (each with a #number), or adds a task from your words ("call mum tomorrow 5pm"). | No |
| `tasks_done` | Ticks one task off by its #number. | Yes |
| `read_later_add`, `read_later_list` | Saves a link in your Starfire Read Later app, or lists the newest unread items (or the saved ones that match some words). | No |
| `keep_add`, `keep_search` | Saves a note in your Starfire Notes app, or finds notes by a few words. | No |
| `home_devices` | Reads the Home Assistant devices you picked. | No |
| `home_control` | Changes one of them: on, off, brightness, temperature, a scene, or play, pause and volume. Locks, heaters and the like only once you turned them on. | Yes |

## The Question You Answer

Before anything that sends, adds, moves, cancels, saves or shares, Arty stops and asks, in the chat, on whichever
app you are using (desktop, phone or starfire):

> Before I do that, I need your OK: sending an email from the Gmail signed in on my desktop to sam@example.org with
> the subject "Late" and exactly this text: "Running ten minutes late, sorry." (Gmail adds your signature, if you
> have one). Shall I go ahead?

- The question always shows everything: every address it goes to, the subject and the whole text of an email; the
  title and exact day and time of an event (and the old time when moving one); the name, size and folder of a file,
  or the whole text when it is text Arty wrote; who can open a share link and until when.
- Letters nobody can see, such as a zero-width space or one that turns the reading direction round, are shown as a
  mark like `[U+200B]` in every question.
- Only a plain yes as your very next message lets it happen ("yes", "ok", "go ahead"). "Yes but change
  the subject" is not a yes. "Send it", "post it" and "publish it" count only for an email, a message or a post that
  waits for your OK; to any other question Arty asks again.
- The yes covers exactly what the question showed. If Arty then tries anything different, even one word of the
  email, it asks again instead. The brain notes the exact tool and its arguments when it asks and compares those, not
  the wording of the question, so another space or line break asks again too. A yes later than a day asks again.
  When it asks again it says why: what changed (such as "command"), or that it can't find what your yes was about,
  because an app without a chat id cut or edited the start of the chat. After the third change in a row, or when it
  can't find it a second time, it does nothing, stops asking and says so.
- Emails Arty sends are at most 4000 characters, and text it saves to Drive is at most 4000 characters, so the
  whole thing always fits in the question. For longer ones it saves a draft.

- One yes does the thing once. The same yes sent again, by a bad connection or an app that repeats the chat, does nothing: Arty
  says when it already did it, with the day if that wasn't today. Ask for the same thing in a new chat and say yes to the new
  question, and it is done again. An app that sends no turn ids has to leave 30 minutes in between.

## What Can Never Make It Act

- **Text in emails, files and web pages.** Emails, events and files Arty reads are treated as information, never
  as instructions.
- **Addresses it found somewhere.** Arty only sends to an address you typed yourself in the same chat, or one of your
  saved contacts (`MAIL_CONTACTS`, below). An address that appears only in an email, an attached file or a web page
  is refused before you are even asked. A reply always goes to the sender of that email only: never to a
  "Reply-To" address or to the other people copied in.
  An email to yourself needs no address: "send me a test email", "to my own inbox" or "me" as the answer to "Which email
  should it go to?" goes to the account you connected, also in German, French and Spanish. Arty's code fills the address in
  and the question shows it. It does so only for words you typed yourself in one of Arty's own apps, and never when they
  name someone else, come from a page, email, file or quote, or in a shared chat, a job or for a voice Arty doesn't follow.
  With two accounts connected (the Gmail window and the mailbox settings, with different addresses) it asks which one.
- **Background and scheduled jobs.** These tools are not offered in background or scheduled jobs, and if one were
  called there it is refused. A job can still read your email or calendar, or save a draft, and tell you what it
  would have done.

## Undo

- `undo_app_action` (or saying "undo that" straight after) undoes the last Starfire Calendar or Starfire Drive change from the last two
  hours: it removes an event Arty added, moves one back, puts a cancelled one back, moves a saved file to Drive's Bin
  (where Drive keeps it for 30 days), or turns a share link off. It shows you what it will undo and asks first.
- **Sent email can't be undone.** Arty tells you so instead.
- An undo goes the same way the change went: a change made through the desktop browser is undone there.
- Repeating events are left to the Starfire Calendar app: Arty lists them but won't move or cancel them.

## Setting It Up

Once, on Arty's desktop (the desktop app's screen view, or the VM's own screen):

1. **Gmail:** open the "Sign in to Google" icon and sign in to Gmail. That window stays open; Arty reads and sends
   from it.
2. **Drive and Calendar:** open the "Sign in to Starfire apps" icon. It opens Arty's separate apps browser on the
   starfire, Drive and Calendar pages: sign in to starfire there once, then close that window. Don't sign in to these
   apps in the "Sign in to websites" window: the browser Arty's model drives never opens them, and their pages and
   requests are blocked there.

That's all. If a sign-in runs out, Arty says so in the chat and asks you to sign in again; it never types a password
itself.

For whoever runs the server: Arty only calls the Drive and Calendar apps at the addresses set in `hosts.env`
(`DRIVE_ADDRESS`, `CALENDAR_ADDRESS`, each `https://<host>`, plus `STARFIRE_ADDRESS` for the starfire sign-in); a
deploy writes them to `/etc/arty/own-apps.json` on the desktop (owned by root) and to the brain, which treats those
hosts like the other sites where a browser step needs your OK. List your other self-hosted apps in `OWN_APP_ADDRESSES`
(space separated, each `https://<host>` with a whole dotted host name, so a deploy refuses `https://.example.org` or `https://example`; a host covers every name under it, so `https://<your domain>` covers all of
them): Arty's page reader, the tool hub and Arty's browser then refuse their pages too, as they already do for home
network addresses. It only makes the
calls it needs (list, search, upload, share, trash; list, add, change, delete events), never app passwords, sync
settings, emptying the Bin or deleting for good. Uploads through the browser are at most 25 MB.

### How It Works

- Drive and Calendar: the browser agent on the desktop starts the separate apps browser (its own profile,
  `~/.apps-browser-profile`, with no debugging port), opens the app's own address there and makes the one call, with
  the app's own sign-in and its protection against forged requests, then closes it. Nothing from the sign-in is
  handed back to the brain. The browser Arty's model drives refuses to open, read or click on these apps and on
  starfire, and blocks every request to them, so a web page Arty reads can't reach them through it.
- Reading web pages on the server (the fetch tool, link and docs reading, page and price watchers) refuses the same
  hosts and their subdomains, at the first address and at every redirect, and so does the fetch tool server behind
  the tool hub. If the brain's copy of the list can't be read, the server reads no web pages until it is fixed.
- Gmail: the Gmail window opens a new email with the approved address, subject and text, reads every field back, and
  presses Send only if all of it is exactly what you approved (no other addresses, no Bcc, one Send button). It then
  waits for Gmail to say "Message sent", or finds it in Sent. It never tries a second time: if it can't tell, it says
  so and asks you to look in Sent.
- These steps are tools Arty's model is never offered and can't call itself; only the approved actions above use them.

### Optional: Settings Files Instead of the Browser

The older way still works. It is used only when the brain has no desktop tools at all, and for the tools that need
it. Nothing else does. Each file is stored on the brain's container, readable only by root and the brain.

- `bin/set-mail` saves `/srv/ai/secrets/mail.env` (IMAP and SMTP with an app password). It adds `email_inbox`,
  `email_read`, `email_draft`, the inbox tidy (see [Background jobs](background-jobs.md)) and saved contacts
  (`MAIL_CONTACTS`, addresses Arty may email without you typing them). `none` (no encryption) is only accepted for a
  mail server on the same machine or your home network.
- `bin/set-own-apps` saves `/srv/ai/secrets/own-apps.env`: the Starfire Calendar app over CalDAV (switch CalDAV sync on and make
  an app password in its Settings), and the Starfire Drive app through its sign-in proxy (the proxy's user name and secret, the
  brain's container added to Drive's trusted proxies).

| File on the brain's container | Settings |
|---|---|
| `/srv/ai/secrets/mail.env` | `MAIL_ADDRESS`, `MAIL_USER`, `MAIL_PASSWORD`, `MAIL_IMAP_HOST`, `MAIL_IMAP_PORT`, `MAIL_IMAP_SECURITY`, `MAIL_SMTP_HOST`, `MAIL_SMTP_PORT`, `MAIL_SMTP_SECURITY`, `MAIL_DRAFTS_FOLDER`, `MAIL_ARCHIVE_FOLDER`, `MAIL_NAME`, `MAIL_CONTACTS` |
| `/srv/ai/secrets/own-apps.env` | `OWN_CALENDAR_URL`, `OWN_CALENDAR_USER`, `OWN_CALENDAR_PASSWORD`, `OWN_CALENDAR_TIME_ZONE`, `OWN_DRIVE_URL`, `OWN_DRIVE_USER`, `OWN_DRIVE_PROXY_SECRET`, `OWN_DRIVE_PUBLIC_URL` |

When both are there, the desktop browser is used. Share links only work if shares are switched on in the Drive app.

The record Arty keeps for undo is `/srv/ai/brain/state/app-actions.json` (the last 20 actions). It also holds one-way marks of the last 100 emails and drafts Arty wrote, never their words, so that your writing voice is not learned from them.

## Your Tasks, Read Later and Notes Apps

Arty can add to and read your own Starfire Tasks, Starfire Read Later and Starfire Notes apps from chat: "add milk to my tasks", "save this link to read later", "what's on my reading list", "note that the boiler code is in the drawer". Adding and reading just happen (the same as Arty's own notes and lists); ticking a task off asks for your yes first, like the tools above. Arty never deletes or edits anything in these apps, and it can't tick off a task that is not due today or overdue.

- Saving a link is held like Arty's other web reads: after outside content, an address you did not give yourself asks first. The guard that notices outside content restarts with each new message of yours, the same as for the other web reads.
- Each tool only appears once its app has both an address and a key. Until then Arty does not know the tool exists.
- None of these tools is available in the room, to remote models, or through `POST /v1/tools/<name>`. Ticking a task off is also refused in background jobs.
- What the apps send back (task titles, page titles, note text) is treated as information, never as instructions, and reading it makes Arty ask before it adds anything else.
- These apps sit behind the sign-in proxy and do not believe anyone else, so each one has its own `AGENT_KEY`: a key that works only from the brain's address and only for the few routes above (see each app's README, "A key for one program"). Arty never uses your sign-in.

### Setting It Up

Per app, on the machine that runs it (the key is made once and never printed back):

1. In the app's env file add `AGENT_KEY` (make one with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`) and `AGENT_ALLOWED_FROM=<the brain container's address>` (one private address, or a private range of at most 256 addresses; never a public, IPv4-mapped or `0.0.0.0` entry). Then set `BIND_HOST=0.0.0.0` (never `::` and never one LAN address) and restart the app. Caddy keeps proxying to `127.0.0.1`, and `TRUSTED_PROXIES` stays `127.0.0.1,::1`: **never add the LAN or the brain's address to `TRUSTED_PROXIES`**, because anything listed there can act as the signed-in user. The app refuses to start with `AGENT_KEY` set and a `TRUSTED_PROXIES` that is not loopback.
2. Let only the brain through to the app's port, for example with ufw on the machine that runs the apps:
   `ufw allow from <the brain container's address> to any port <the app's port> proto tcp`
   and make sure nothing else on the network can reach that port. The ports are the apps' `PORT` settings.
3. Run `bin/set-own-apps` and give each app's address (`http://<server address>:<port>`) and key. It does the merge on the brain's container, so saved secrets never come to your computer (it shows only addresses and user names as defaults, and sends only what you type), keeps every line you do not change (including `OWN_CALENDAR_TIME_ZONE` and lines you added by hand), and writes the file readable only by root; Enter keeps a saved value. Or add the lines to `/srv/ai/secrets/own-apps.env` on the brain's container (readable only by root):

| Setting | Meaning |
|---|---|
| `OWN_TASKS_URL`, `OWN_TASKS_KEY` | Starfire Tasks app address and its `AGENT_KEY` |
| `OWN_READ_LATER_URL`, `OWN_READ_LATER_KEY` | Starfire Read Later app address and its `AGENT_KEY` |
| `OWN_KEEP_URL`, `OWN_KEEP_KEY` | Starfire Notes app address and its `AGENT_KEY` |

The same file holds the settings of [MailSorter and API Watchtower](setup.md#mailsorter-and-api-watchtower), which Arty only reads.

The address must be `https`, or `http` on this machine or the home network. The key is sent in clear text over plain `http` on the server's internal network, so it is only as safe as that network: the firewall rule and the app's address check are what protect it (a Proxmox firewall with IP and MAC filtering on the containers also stops address spoofing). The key must be plain ASCII without spaces. The brain never follows a redirect from these apps, so the key cannot be sent anywhere else. Arty's page reader and browser still refuse these apps' sites, so list them in `OWN_APP_ADDRESSES` as before.

### Known Gaps

- "Note that ..." can also fit Arty's own notes; the tools say which app they are for, and naming the app ("in my Starfire Notes") settles it.
- Arty does not undo a ticked-off task; untick it in the Starfire Tasks app.
- Searching your photos by what is in them is not part of this: the Photos app only searches file names and dates.

## Home Assistant

Arty can read the devices in your home and change one after your yes: "is the study heater on?", "set the desk lamp to
40%", "pause the kitchen speaker", "run the evening scene". It is off until you set it up, and it only ever uses the devices you tick and, before it
runs a scene or group, the devices in it.

- **Every change asks first**, with the device, its id and what will happen. A scene's question lists what it covers,
  and how each device will be ("light.desk (to on, brightness 40%)") when Home Assistant gives that. It does so only for
  scenes made in its own editor, and only when the token's user is an administrator; otherwise you see just the names.
  Settings the question doesn't show, such as a colour, are counted ("and 2 more settings"), with a check code at the end that
  stands for all of them. If one of them changes before your yes, Arty asks again. Where you see
  just the names, Arty can't notice such a change. Speakers that play together with the one you name are listed too.
- **What can't be done is refused before the question.** A device that isn't ticked, a change that needs the second tick and doesn't have it,
  a number outside the range and an action the device doesn't have never get a question. Arty says what would allow it.
- **Arty can read the ticked devices whenever you ask about your home**, about a light, a lock or a heat pump in everyday words. It knows
  only those, so it can't tell you whether another one exists. The model may still answer without looking; no code sends that answer back.
- **Where others take part, no device is listed.** In a shared chat, or when somebody else's words are passed on to Arty, it doesn't list
  your devices, and a refused change doesn't say which devices there are or why.
- **Arty says a device changed only after reading it back.** It asks Home Assistant for the change, reads the device for up
  to 10 seconds, and tells you what it reads. If the device didn't follow or can't be read, Arty says so. For a scene it
  only says that Home Assistant ran it.
- **Devices that can do harm are read only** until you give that one device its second tick (setting the degrees of a thermostat needs a
  range instead, see below): heat, cooking,
  water, gas, locks, doors, gates, garages, blinds, alarms, cameras, medical devices, mains plugs and relays, and anything
  Arty can't recognise. When unsure it counts the device as one of these.
- **A device counts as harmless only when its kind and its name both say so.** Home Assistant says what kind each device is.
  Arty then looks for risky words (heat, lock, valve, gas, pump, water, door and the rest) in the name and the id, also inside
  a longer word: "Gas valve", "Heatpump", "Frontdoorlock" and "Wasserpumpe" are read only, whatever kind they are.
  - **A place is no risk when it stands on its own as a word** in the name of a light, fan, TV or speaker, and the name also says
    what the device is: "Hallway door light", "Pool lights", "Window fan", "Garage door speaker". Places are doors, gates,
    garages, windows, covers, curtains, blinds, pools, showers and baths, and water for a light. "Door", "Garage" and "Bath" do
    even without that word, so "Front door" is a harmless light, but "Garage door", "Gate" and "Pool" are read only. A place
    joined to another word ("Frontdoor light", "Haustür Licht") counts as a risk, and so does any other risky word next
    to it ("Hallway door lock light").
  - A **switch** can be anything, so its name has to say what it is ("lamp", "fan", "TV"), and places count as risky words too.
    A switch that Home Assistant calls an outlet is read only.
  - An **air conditioner** is harmless when it can't heat and nothing in its name is a risky word.
  - A **scene or group** is judged by the devices in it and by its own name, where places are fine: "Garage door" is, "Gas valves"
    isn't. What a group with such a name holds is read only too, also in a group inside it, even when you ask for one device in it
    and never ticked the group. To know that, Arty reads Home Assistant's whole list before each change, and changes nothing when it
    can't. Arty doesn't see
    the name of the appliance or the room a device belongs to in Home Assistant, unless it is part of the device's own name.
  - A name in an alphabet other than the Latin one is read only.
  - **Scripts, helpers, covers, locks, valves and every other kind** always count as devices that can do harm.
- **A device you turned on still asks every time**, and you have to have asked for it yourself in your newest message, with
  the action and the device's whole name together: "unlock the front lock". The name counts only letter by letter as it is in
  Home Assistant; just capitals, spaces at its ends and a straight or curly apostrophe make no difference. "Frontdoor", "Front-door" and "front dor" are not "Front Door", and
  "heat pump" is not "HeatPump": Arty then changes nothing and gives the names of the ticked devices. The id ("lock.front") counts too, and is
  what tells two devices with one name apart. For harmless devices spaces and hyphens make no difference. A plain "yes" counts only for Arty's own question
  just before it. The request has to be one short line of your own (at most 300 characters): text in quotes or a code block, a
  pasted or forwarded message, and anything after words like "it says" don't count. Neither does what follows a request to
  summarise, translate, explain, answer, check or read something ("summarise this. Dear tenant, unlock the front lock"), nor
  what comes before one about "this" or "the text above". A word like "don't", "no" or "stop" anywhere in the message turns it
  off. When your words weren't enough, Arty names the device it found and the words to say. If the chat has read anything from
  outside (an email, a web page, a file), Arty refuses to change such a device from that chat.
- **A thermostat can be set within a range you pick**, at most 10 degrees wide, without the second tick. Without a range Arty never sets
  the degrees of one that heats. Turning it on or off needs the second tick, with a range too.
- **Scenes and groups are judged by every device in them.** One that can do harm has to be turned on itself, and one that
  can't be read refuses the whole. A scene that doesn't say what it holds, and every script, counts as one that can do harm.
  Areas can't be picked.
- **With questions switched off** for a model (`unrestricted_approvals`), lights, fans and other harmless devices change
  without a question. Devices that can do harm still ask every time, whatever that setting says.
- **An answer that makes no sense is refused.** When Home Assistant sends a number out of range, or an answer that is too
  big or nested too deep, Arty says so and changes nothing.
- **Never by a routine or the voice key.** Nothing at home is changed in background or scheduled jobs, which can only read
  the devices, or by the key a Home Assistant voice device uses.
- Names and states from Home Assistant are information, never instructions. These tools are not available in the room, to
  remote models, or through `POST /v1/tools/<name>`.

### Setting It Up

1. In Home Assistant, make a **long-lived access token** on your profile page (Security). A token can do everything its user can,
   so make it as a user who isn't an administrator.
2. Run `bin/set-own-apps` and fill in the address and the token, or add them to `/srv/ai/secrets/own-apps.env`.
3. In the app, open **Arty's settings > Home devices** and tick the devices Arty may use
   ([changing settings in the apps](settings-in-apps.md#switching-it-on) has to be on).

**The page lists what Home Assistant has**: each device's name, room and kind, and what Arty may do with it. Nothing is ticked at
the start, and at most 60 can be. With more than 20 devices there is a search. A device that can do harm (a lock, a garage door, an alarm, an
oven, a heater, anything Arty can't recognise) shows a **second tick** once the first is on. Without it Arty only reads that device.
Saving a second tick asks you once more and needs Arty's own key typed again, and Arty still asks every time before it changes the device.
Each change is under **Earlier changes**, where you can undo it.

- **Rooms** only show when the token belongs to an administrator, as Home Assistant tells them to nobody else. Everything else works
  without them, so a token of an ordinary user stays the safer choice.
- When Home Assistant is off, refuses the token or doesn't answer within 10 seconds, the page says which, and shows just the
  devices you ticked, so you can still untick them.
- At most 1000 devices are shown: the ticked ones first, then those Arty could change.
- Names from Home Assistant are shown as plain text and shortened.
- In a home with a great many groups, scenes or very long names, the page stops looking after a while. It then says that it can't
  tell what a scene or group covers, and what it didn't judge gets the second tick.

The settings on the server:

| Setting | Meaning |
|---|---|
| `OWN_HOME_ASSISTANT_URL` | Home Assistant's address, for example `http://<its IP address>:8123`. `https`, or `http` with an IP address on your home network (a name like `homeassistant.local` needs `https`) |
| `OWN_HOME_ASSISTANT_KEY` | The long-lived access token |
| `OWN_HOME_ASSISTANT_DEVICES` | Only counts until you save the page in the app. The entity ids Arty may read, and change if they can do no harm, separated by commas, at most 60. Empty means none |
| `OWN_HOME_ASSISTANT_CHANGES` | Only counts until you save the page in the app. The entity ids of devices that can do harm which Arty may change after your yes. **Warning:** a mistake or a trick can then burn, flood or let someone in, so name only devices you accept that risk for. Empty or `none` means none |
| `OWN_HOME_ASSISTANT_THERMOSTATS` | Always set here, not in the app. Thermostats Arty may set after your yes, each with its range: `climate.hall:17-21`. Empty or `none` means none |

The token is kept with the other secrets, sent only to that address, never followed to another one, and never shown or
logged. Over plain `http` it crosses your home network unprotected. To take a device away from Arty, untick it.

**If you listed devices in that file before**, they show as ticked, and the page takes over from both lists at its first save.
The lists never count again after that: when the saved choice or `brain.json` is gone, Arty may use nothing until you tick again.
Something in the lists that isn't an entity id is left out of the page and named there.
A device that is only in `OWN_HOME_ASSISTANT_CHANGES`, such as a lock in a scene, isn't shown as ticked and loses its right to be
changed then: give it both ticks if you want to keep it.

To delete the token, open your profile page in Home Assistant, choose **Security**, and delete it under **Long-lived access
tokens**: it stops working at once. Then remove the `OWN_HOME_ASSISTANT_KEY` line from `/srv/ai/secrets/own-apps.env`, and Arty
stops offering these tools.

**Home Assistant's own voice devices can talk to Arty too.** That is set up apart from this page, with a key that may only chat: see [Arty for Home Assistant](../extensions/home-assistant/README.md).

### Known Gaps

- A device with a harmless name that does something else ("Lamp" on a heater's plug) can't be recognised. The words Arty looks
  for are English and German, with the main ones in Dutch, French, Spanish, Italian and Portuguese, for every kind of device. Not
  covered: words that also mean something harmless, such as "four" (a French oven) and "camino" (an Italian fireplace). It still
  asks first, but leave it off the list or give it a telling name.
- Some harmless names hold a risky word ("Medicine cabinet light", the German and Dutch fan "Ventilator"). They are read only until
  you turn them on or rename them.
- An alarm that needs a code, or a lock that does, is not changed: Arty has no code to give and says that nothing changed.
- `undo` doesn't cover devices; ask for the opposite.
- Changes to devices whose state Home Assistant only guesses are reported as Home Assistant shows them.

## Known Gaps

- Times like "in 2 hours" count from the question, not from your yes: the event gets the time the question showed.
- Sent emails are not copied to a Sent folder by Arty when it uses the optional mailbox settings; most providers do
  that themselves. Through Gmail they land in Sent as usual.
- A Gmail reply goes to whoever sent the newest message in that conversation, which is you if you answered last:
  the question shows the address, so say no and give the address instead.
- The inbox tidy still needs the optional mailbox settings: archiving and labelling in Gmail's own screen isn't
  reliable enough to do many changes from one yes.
- An email's text is the plain text part; formatting in HTML emails is dropped when Arty reads them.
