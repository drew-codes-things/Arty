# Arty for iPhone (native app)

An app of its own for iOS 16 and later. It carries its own pages (the files of `apps/ios`) and loads nothing from the server but Arty's API, and ArtyBox when you open it. Swift does everything a page can't or must not do: it keeps the key, talks to the server, listens, speaks, calls, records and notifies.

## How it works

- **Pages.** `index.html`, `app.css`, `js`, `fonts` and `icons` of `apps/ios` go into the app bundle and are shown from `arty-app://app/` by a `WKURLSchemeHandler`. A content policy and a WebKit rule list block every web address in the view. Links open in Safari, Phone, Messages or Mail.
- **Bridge.** The page posts messages to the handler `arty` (`apps/ios/js/native.js`, `Arty/PageBridge.swift`). Only the main frame of the app's own page is answered. A call names a path under `/v1/` or `/arty-files/`; Swift adds the key and sends it with `URLSession` to the one paired server. Answers stream back in pieces. A stop or a time-out in the page ends the real request.
- **Key.** Address and key are stored together in the Keychain, on this iPhone only. The page never gets them. Arty's own key, which the settings pages ask for, is typed on the page: the page holds it while it is open, and it goes over the bridge as a field of its own, with those requests only and to the same proven server.
- **At home over plain http** (private addresses and `.local` names only) the server first proves with `/v1/identity` that it knows the key; until then neither the key nor the access token is sent. A proof lasts five minutes and ends when the network changes.
- **Outside over https** the Cloudflare access id and secret go with every request. No redirect is ever followed; one to the access page is told as "access refused".
- **Linking.** Scan the link code from Arty Desktop: the iPhone works out its own key (SPAKE2, in Swift). Or type address, key and access token.
- **ArtyBox** opens in a view of its own (`arty-box://app/artybox/`). Its files come from your server, as in the Android app, once that server has proved itself at home, and without the key. The key goes only with the few API paths ArtyBox needs.

## Compared with the Android app

| Feature | iPhone | How, or why not |
|---|---|---|
| Chat, models, reply mode, confidence, ratings, retry, steps, wait note, share links | Same | The app's own page |
| Files, photos, camera | Same | iOS's own pickers |
| Files Arty made, pictures | Same | Opened in the chat or handed to the iOS share sheet |
| Arty's PC: watch it and take over | Same | The app's own page |
| Check-ins | Another way | A notification with Start and Skip, never a ring: iOS lets an app that isn't open ring only through push. The app always tells Arty that it can't ring, and that a call goes on |
| Outbox, messages dropped when the address changes, snooze | Same | A message that never left the phone waits and is sent again |
| Undo bar, answer later, memory (search, text, history), quiet hours, watchers, wake words | Same | |
| Updates, tasks, Allow cards, calendar, schedules | Same | |
| Computers (Arty CLI from the phone) | Same | |
| Approve a computer that asks to join | Extra | More > Approve a computer |
| ArtyBox and the character page | Same | Own view; hold to talk uses the iPhone's speech recognition |
| Microphone, answers read aloud | Same | Tap the microphone; it sends after a short silence and reads the answer out |
| Calls | Same, and you can talk over Arty | Android only lets you tap to interrupt. Arty says a short first sentence at once, or how far it is when it takes long. The call goes on with the phone locked |
| Lecture recording | Same | Goes on with the phone locked. While it runs the microphone, calls, reading aloud and ArtyBox are off and say why. A phone call pauses it; it goes on afterwards, or it stops, the page says so at once and what was recorded stays. A recording is kept on the iPhone until you send or delete it, or choose Forget everything |
| Saved chats while the server is away | Same | A line at the top says what is wrong: can't be reached, too old, not your Arty, key refused, access refused |
| Link by QR code, keys in secure storage | Same | Keychain instead of Keystore |
| Notifications, a switch per kind, Approve and Deny with unlock | Another way | Made on the phone: for about half a minute after you leave the app, during a call or a recording, and when iOS lets the app check (it decides when, often hours apart). A question's words stay off the lock screen |
| "Arty has replied" | Another way | As above |
| Share sheet in | Another way | Files and pictures: choose Arty in the share sheet or Open in. Text and links: a Shortcut with "Send text to Arty". A share extension is a second app to sign, with a shared group |
| Quick tile, Talk and Call buttons of the widget | Another way | "Talk to Arty" and "Call Arty" in Shortcuts, Siri, Back Tap or the Action button |
| Widget with the latest message | Left out | It is a second app to sign and needs a shared group to read the message; a free Apple ID has few app ids |
| Call or text someone | Another way | Opens Phone or Messages; you pick the contact in Messages. A call needs the number |
| "New version" banner | Another way | The app says when the server is too old. New versions of the app are installed from a computer |
| Live connection all the time, start after a restart | Not possible | iOS stops apps that are not in use |
| Push messages | Not possible | Need a paid Apple developer account |
| Alarms, timers, opening other apps | Not possible | iOS gives apps no way to set the Clock's alarms or open any app by name |
| Battery level told to Arty | Left out | Small, and not asked for |

Two things to know. If the iPhone has no English speech model on it, iOS sends what you say to Apple to turn it into text; Settings > General > Keyboard > Dictation downloads one. And your chats are in the app's web storage, which goes when the app is deleted.

## Layout

- `Arty/Logic/`: rules without any iOS screen code, checked by `Tests/main.swift`.
- `Arty/`: the parts that touch iOS. `AppParts.swift` puts them together. Only `AudioOwner.swift` changes the shared sound session; who may use it when is in `Logic/AudioUsers.swift`.
- `generate_project.py`: writes `Arty.xcodeproj` and the app icon. Run it after adding or removing a Swift file; the output is committed. `python3 -m unittest discover -s tests` checks it.
- `Config.xcconfig`: the one place for the bundle id (`ARTY_BUNDLE_ID`), version and build number.
- The page's side of the bridge is tested in `apps/ios/tests/native*.test.js` with a stand-in for the native part.

## Build the IPA (on a Mac with full Xcode)

1. Install Xcode from the App Store, open it once, accept the licence, then `sudo xcode-select -s /Applications/Xcode.app/Contents/Developer`.
2. Set a bundle id of your own in `Config.xcconfig`. A free Apple ID cannot use one that someone else already registered, so make it unique, for example `com.yourname.arty`.
3. Run `./build-ipa.sh`. It refuses with a message if only the Command Line Tools are installed. It archives with `CODE_SIGNING_ALLOWED=NO` and writes `build/Arty-unsigned.ipa`. Build from the whole repository: the pages come from `../ios`.

Run the logic checks without Xcode (needs only `swiftc` and the macOS SDK):

    swiftc -O Arty/Logic/*.swift Tests/main.swift -o /tmp/arty-logic-checks && /tmp/arty-logic-checks

## Install by sideloading

1. Open Sideloadly or AltStore on your computer and sign in with your Apple ID (a free one works).
2. Choose `Arty-unsigned.ipa` and your iPhone. The tool signs it with your Apple ID and installs it.
3. On the iPhone, trust the developer under Settings, General, VPN and Device Management. iOS 16 and later may also need Developer Mode switched on (Settings, Privacy and Security).
4. A free Apple ID signature lasts 7 days. Re-sign before it ends by repeating step 2 (AltStore can refresh automatically while its helper runs on your computer). Your chats and the link stay when you re-sign with the same bundle id.

A free Apple ID, as Apple documents it, allows 3 active sideloaded apps per device and 10 app IDs per 7 days, each signature expires after 7 days, and push notifications are not available.

Newer Xcode versions may need the iOS platform downloaded first (Xcode, Settings, Components, or `xcodebuild -downloadPlatform iOS`) before `build-ipa.sh` can archive.

## Status

**Unverified: no Swift file here has been compiled yet.** The page's side and the project file are tested; the big-number steps of linking were checked by running the same steps in Python against the shared test values.

### To try on a Mac

- The logic checks above, then `./build-ipa.sh`.
- That `Arty.app` holds `index.html`, `app.css`, `js`, `fonts` and `icons`.
- That the build gives no warning "nearly matches optional requirement": iOS never calls such a function.

### To try on a real iPhone

1. Link by QR code at home (http) and through Cloudflare (https); link by typing; a wrong key; a used code.
2. Chat, stop the server in the middle, send while offline, come back. Change to another server while a message waits.
3. Send a photo, a camera picture and a file of about 90 MB; watch the memory. Save a file and a picture from Arty.
4. That the page starts at all under its content policy, and that a web address in it is blocked.
5. Microphone, reading aloud, and the first question for permission.
6. A call: on the speaker, does Arty stop for you and not for its own voice? With a headset, with the phone locked, muted and locked, and when a real phone call comes in.
7. A lecture of an hour with the phone locked, one cut off by killing the app, and one with a phone call in the middle: is the whole recording there, and does the page say Paused during the call? Read aloud, the microphone, a call and ArtyBox during a lecture: each says why not.
8. Notifications: lock the phone while Arty is thinking; Approve and Deny from the lock screen; a kind switched off; a check by iOS after some hours.
9. A check-in: the notification, its Start and Skip from the lock screen, one that is past due (no sound), one already answered on another device, and none during a call.
10. A question that takes long, in a call and read aloud: one busy line before the answer, none after it began, and the next sentence waits for the last.
11. Arty's settings on a linked iPhone with Arty's own key typed, and taking over Arty's PC.
12. Files from the share sheet, the three Shortcuts, and both when the app was closed.
13. ArtyBox: loading at home (http) and outside (https), the character, chat, hold to talk, stop.
14. Scanning the link code: the question comes once the scanner has closed. Linking the same Arty again while a call's answer is pending.
15. After an update of the app and after 7 days: are chats and link still there?
