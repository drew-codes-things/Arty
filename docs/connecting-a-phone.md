[Arty](../README.md) / [Docs](README.md)

<div align="center">

# Connecting a Phone

**Link Arty for Android or Arty for iPhone by scanning a QR code from Arty Desktop. Nothing to type, and the code holds no keys.**

</div>

---

## The Quick Way: Scan the Link Code

Without Arty Desktop, Arty's own [start page](easy-install.md#the-start-page) at `/start` shows the same code.

1. On the computer, open **Arty Desktop**, then its tray menu (the Arty icon by the clock) and choose **Link a
   phone…**. Arty's window shows a QR code and the list of phones already linked.
2. On the phone, open Arty and tap **Scan QR code**:
   - **Android**: on the **Connect to Arty** screen, or later in the chat menu's **Brain connection**. The scanner
     is Google's, so the app needs no camera permission.
   - **iPhone**: on the first screen. If Arty is already set up, use **More > Forget the keys on this iPhone**
     first. Allow the camera when asked.
3. **Android** asks "Link this phone with Arty at *address*?". Check it's your Arty, then tap **Link**. The
   **iPhone app** ([apps/ios-native](../apps/ios-native/README.md)) asks the same, tries the home address when
   Cloudflare stops it, and keeps the key in the Keychain.
4. Arty's window says **Linked** with the phone's name, and the phone is in the **Linked phones** list. Tap **Done**.

### Why the code is safe to show

- The code holds the brain's address and a **one-use offer**, nothing else: no API key, no Cloudflare secret.
- It works **once**, and only for **two minutes**. A photo of it taken later, or a second phone scanning it, gets
  "This code has run out or was already used".
- The phone proves it read the code without ever sending the code: the phone and Arty each work out the same new
  key from it (the same kind of pairing Arty Desktop uses to link starfire). The key itself never crosses the
  network. Something that pretends to be Arty can't finish the link, and the phone refuses its answer.
- The phone gets **its own key**, so it can be cut off on its own (below) without touching any other device.
- If the computer reaches Arty through Cloudflare, Arty hands the phone the Cloudflare service token only after
  the phone has proved it scanned the code. The token is never in the QR code.

Where the key is kept: on Android, encrypted with a key that never leaves the phone's Keystore; on the iPhone, in
its Keychain.

### Removing a phone

In Arty Desktop, tray menu > **Link a phone…** > **Linked phones**: tap **Remove** and then **Tap again to remove**.
The phone can't use Arty from that moment. Its chats stay on the phone. Phones also show in the iPhone app's
**More > Approved devices**, where **Turn off** does the same.

If a phone is lost, remove it there. Nothing else needs changing: no key was shared with it.

## Linking Away From Home (Cloudflare)

The phone does the link through the brain's public address (`https://arty.<your domain>`) when the computer has one.
Cloudflare Access blocks anything without the service token, and a phone that has not linked yet has none, so the
link page needs its own small Cloudflare rule. Do this once:

1. Cloudflare dashboard > **Zero Trust** > **Access controls** > **Applications** > **Add an application** >
   **Self-hosted**.
2. Name it "Arty phone link". Domain `arty.<your domain>`, path `link/phone`.
3. Give it one policy with action **Bypass** for **Everyone**.

Only `/link/phone/...` is opened. Those two steps take nothing but the one-use offer, refuse anything that can't
prove it scanned a code, and stop after five tries per code and thirty a minute. Everything else, including
`/v1/...`, stays behind the "Arty API" application and its service token. See [cloudflare.md](cloudflare.md).

Without that rule:

- **Android** tries the public address, and when Cloudflare stops it, tries the home address in the code instead.
  So linking works on your home Wi-Fi, and the phone still saves the public address for later.
- **iPhone** does the same.

## Typing Them In Instead

Choose **Enter details manually**. **Where do I find these?** under the fields gives this list in short.

### Brain address

- Away from home: `https://arty.<your domain>`, the hostname routed through the tunnel ([cloudflare.md](cloudflare.md)).
- Home network only: `http://<AI_ADDRESS>:8081`.

### App key (`ARTY_API_KEY`)

On the machine running the brain, `provision.sh` saves it to `/srv/ai/secrets/arty-api.txt`. From the Proxmox host:

```bash
pct exec 104 -- cat /srv/ai/secrets/arty-api.txt
```

A computer with Arty Desktop connected has it as `api_key` under `brain:` in its `arty_config.yaml`
(`~/.config/Arty/` on Linux, `%APPDATA%\Arty\` on Windows). Run these in your own terminal, not in a shared or
recorded one. A phone set up this way shares that key, so it can't be removed on its own: the link code is better.

### Cloudflare Access client ID and secret

These are a Cloudflare Access **service token**:

1. Cloudflare dashboard > **Zero Trust** > **Access controls** > **Service credentials** > **Service Tokens**.
2. The **Client ID** is shown next to the token's name.
3. The **Client Secret** is only shown once, when the token is made. Arty Desktop keeps a copy as
   `access_client_secret` (and the ID as `access_client_id`) in `arty_config.yaml`.
4. If the secret is lost, open the token's menu and choose **Rotate secret**. You can keep the old secret working for
   a while (one hour to 30 days), so the other apps keep working until you've given them the new one. Or make a new
   token and add it to the **Arty API** application's **Service Auth** policy (Access controls > Applications).

### Older setup codes

starfire's **Make a key** and older Arty Desktops show a code with a key in it. The phones still read those. Treat
such a code like a password: don't photograph it or show it on a shared screen.

## Asking the Phone to Do Things

Once linked, Arty can ask the phone to do a few things. Arty only suggests them; **the phone shows its own Allow
card with exactly what will happen, and nothing happens until you press the button on it**.

| Ask | Android | iPhone |
|---|---|---|
| "Text Sam saying I'm running late" | Card shows the words. You pick Sam from your own contacts on the card (or **Pick from contacts**), then **Send**. The first time, Android asks to let Arty send texts; say no and Messages opens filled in instead | Card shows the words; **Open Messages** opens them, and you pick who in Messages |
| "Set an alarm for 7am" | Card shows the time and label; **Set alarm** sets it in the Clock app | Not possible from the iPhone app: Arty says so |
| "Set a timer for 10 minutes" | Card shows the length; **Start timer** | Not possible: Arty says so |
| "Open Spotify" | Card lists the matching apps on the phone; pick one, then **Open** | Not offered |
| "Call Mum" | Opens the dialler; you press call | Opens the call for a number |

Safety rules behind it:

- **Recipients come only from the phone.** Arty sends a name to search for, never a number to use: you choose the
  contact on the phone.
- **Only from a chat you are in.** Only Arty's own code adds these requests, only to the reply to a message you sent
  from the phone. Scheduled tasks and other background work never can, and if a model is tricked by a web page into
  writing one into an answer, the brain removes it before the phone sees it.
- The card ignores taps for its first second on screen ("New question"), so a tap meant for something else can't
  press it.

## Letting Arty Work Other Apps (Android)

Off by default, and **never tried on a real phone**: only the rules and the build are tested. For things no other tool
can do, Arty can work another app through its screen: read it, tap, type, scroll and go back.

**Switching it on** takes three steps:

1. **More > Work other apps > Let Arty work other apps**.
2. **Arty: work other apps** in Android's accessibility settings (the page has a button to them).
3. Tick the apps Arty may work, on the same page in Arty.

**How the list works:**

- No app is ticked at first. In an app that isn't ticked, Arty reads nothing and presses nothing.
- Only you can tick an app, on the phone. No chat message, card or server setting can do it.
- Banks, wallets, payment, password and sign-in code apps, app stores, Android's settings and Arty itself can't be
  ticked, so they aren't on the list. Nor can apps for government, tax, identity, credit scores, insurance, pensions or
  investing, private vaults, terminals, remote control, VPN or device management. Arty finds them by name, and by asking
  Android which apps offer tap-to-pay or a VPN, fill in passwords, open payment, sign-in code, identity or remote computer
  links, manage the phone, or act as a store. An app that is blocked later loses its tick. One with an unusual name can
  still show up: don't tick it.
- A browser can be ticked only after a warning, because it can show any website, your bank's too.
- While the switch is on, the names of the ticked apps go to your Arty with each message, so it knows what it may ask for.

**What happens when you ask:**

1. Arty first asks to read the app's screen. The card names the app; press **Allow**.
2. The words on that screen go to your Arty as a numbered list (at most 60 lines).
3. Arty puts the next steps on a new card: what is open there ("Send to Bob in Signal"), every tap, the exact words to be
   typed, and a plain warning on a button that sends, calls, deletes, archives, posts or confirms. At most 12 steps to a
   card. Changed steps are a new card. For a message with its own To line, such as a mail, the card names everyone it goes
   to, copies too, as far as the screen shows them. It says so when Arty can't see who that is.

The card is only on the phone. It can't be approved from Telegram, Discord or a computer.

**A card works one screen**, the one it was made from:

- Before the first press Arty reads the screen again. It has to be the same as when it was read, to the letter. A new
  message, another chat, another recipient or another time in the app means nothing is pressed. Only the clock in
  Android's status bar may move on, as Arty doesn't read it.
- Before every later press the title of the window, the header at the top, the selected item and the title of a note have to
  be the same, letter for letter. When a press opens another screen, Arty stops there and reads it, and the next steps go
  on a new card.
- A screen that doesn't say what is open is only read and scrolled.
- A card is good for one Allow, and for five minutes. It ends sooner when Arty reads a screen again or the app restarts. It
  then says that it is out of date, and its button **Look again** asks Arty to read the screen anew. The brain holds to the
  same rule.
- The phone forgets what it last read as soon as the switch goes off, Android ends the service or the screen goes off, which
  is before it locks.

**While it runs** a notice with **Stop** stays on the screen. It ends at Stop, when the screen goes off, the phone locks
or a call comes in, when another app comes to the front, or after a minute in which nothing moved on.

- A press is never repeated. When Android reports that one didn't work, it may have worked all the same, so Arty stops
  and says so.
- The next step waits until the screen has changed. When it doesn't, nothing more is pressed.
- A thing from the list is pressed only while the same things are around it as when Arty read it. When a new mail has
  moved the list, nothing is pressed and Arty reads the screen again.

**An amount of money** anywhere on a screen, such as "£20", "50,00 EUR" or "199:-", means Arty presses and types nothing on
it. It can still read and scroll it. The same goes for a currency by name ("twenty euros") as soon as a button on that
screen says yes in some way (Yes, OK, Confirm, Next, Send, Pay), also when no amount stands beside the name.

**Screens that are always refused**, in a ticked app too. Nothing is pressed, typed or sent, and Arty asks you to do that
step yourself:

- A password, PIN, passcode, one-time code or card number: a box for one, words for one with digit buttons or as a
  heading, or a full number pad that isn't a calculator's.
- A box that takes only digits or at most 8 characters, three or more boxes of the same name, or a box without a name on a
  screen that speaks of a code, number, PIN, TAN or phrase. So a list with many unnamed boxes is refused too.
  A time picker is not taken for a code: two or three such boxes with a colon between them, or named hour and minute, that
  hold nothing but a time.
- A box for a passport, identity card, social security, tax or driving licence number.
- A button such as "Yes, it's me", which lets somebody sign in.
- A recovery phrase: words for one, or twelve words in a numbered list.
- An amount of money together with words such as pay, buy, order, checkout, transfer, send money, subscribe, donate,
  bid or book, anywhere on the screen, or with a button that confirms.
- A button with such a word, also without an amount, and a button that is a price.
- A button in letters the lists don't cover, such as Chinese or Cyrillic.
- A screen with too much on it to check it all.

The words are in English, German, Dutch, French, Spanish, Italian, Portuguese, Polish, Swedish, Danish and Norwegian. The
app itself is only in English. When in doubt Arty refuses, so it also stops at harmless screens, such as an inbox with
"Your order" in it or a channel with a Subscribe button. It can still miss one: another language, an unusual wording, or
words that are only in a picture. [80 screens and what Arty does with them](phone-screens.md) shows the rules at work.

**It takes no pictures**, and leaves out password fields, fields Android marks as sensitive, what is typed in a box, and
numbers that look like a code when the screen speaks of a code.

The phone decides all of this, before every step. The brain checks the app, the steps and the list again. Words from
another app are treated like a web page: information, never instructions. For the rest of that chat, Arty asks first
before things such as commands, saved memories and scheduled tasks.

Android can't tell Arty that an app blocks screenshots, so that alone doesn't stop it.
