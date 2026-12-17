# Arty for iPhone (native shell)

A small SwiftUI app (iOS 16 and later) that wraps the Arty iPhone web app (`apps/ios`, served by your Arty server at `/ios/`) in a WKWebView. The web app's own login and key flow runs inside the view and its cookies and storage persist.

## What the app does

- First start: type the server address or scan the setup code QR. The QR is the JSON the Arty setup code uses (`arty` version 1 or 2 with a `url` field). Only the address is read from it; keys are entered or linked inside the web app as usual.
- `https://` addresses are accepted. `http://` is accepted only for a server on your own network (private IPv4 ranges written without leading zeros, local IPv6 addresses, `localhost`, `.local` names and single-word names, which are the hosts iOS's local-networking exception covers) and shows a warning first.
- The microphone and camera are granted to the configured server only. Links to other sites open in Safari.
- Pull down to reload. The gear button opens Settings, where you can change the server or forget it (forgetting also clears the site data).
- No push notifications and no entitlements, so a free Apple ID can sign it.

## Layout

- `Arty/Logic/ServerAddress.swift`: address validation, QR parsing, origin and link checks. Foundation only.
- `Tests/main.swift`: unit checks for that file.
- `generate_project.py`: writes `Arty.xcodeproj` and the app icon. Run it after adding or removing a Swift file; the output is committed. `python3 -m unittest discover -s tests` checks it.
- `Config.xcconfig`: the one place for the bundle id (`ARTY_BUNDLE_ID`), version and build number.

## Build the IPA (on a Mac with full Xcode)

1. Install Xcode from the App Store, open it once, accept the licence, then `sudo xcode-select -s /Applications/Xcode.app/Contents/Developer`.
2. Set a bundle id of your own in `Config.xcconfig`. A free Apple ID cannot use one that someone else already registered, so make it unique, for example `com.yourname.arty`.
3. Run `./build-ipa.sh`. It refuses with a message if only the Command Line Tools are installed. It archives with `CODE_SIGNING_ALLOWED=NO` and writes `build/Arty-unsigned.ipa`.

Run the logic checks without Xcode (needs only `swiftc` and the macOS SDK):

    swiftc Arty/Logic/ServerAddress.swift Tests/main.swift -o /tmp/arty-logic-checks && /tmp/arty-logic-checks

## Install by sideloading

1. Open Sideloadly or AltStore on your computer and sign in with your Apple ID (a free one works).
2. Choose `Arty-unsigned.ipa` and your iPhone. The tool signs it with your Apple ID and installs it.
3. On the iPhone, trust the developer under Settings, General, VPN and Device Management. iOS 16 and later may also need Developer Mode switched on (Settings, Privacy and Security).
4. A free Apple ID signature lasts 7 days. Re-sign before it ends by repeating step 2 (AltStore can refresh automatically while its helper runs on your computer). Your server setting and sign-in stay when you re-sign with the same bundle id.

A free Apple ID, as Apple documents it, allows 3 active sideloaded apps per device and 10 app IDs per 7 days, each signature expires after 7 days, and push notifications are not available.

Newer Xcode versions may need the iOS platform downloaded first (Xcode, Settings, Components, or `xcodebuild -downloadPlatform iOS`) before `build-ipa.sh` can archive.

## What needs a paid Apple Developer account

TestFlight, the App Store, signatures that last a year, and push notifications. None are used here.

## Status

Not yet built on a Mac with full Xcode. The Swift logic file is typechecked and its unit checks run with the command-line compiler; the SwiftUI and WebKit files, the project file and the build script's archive step still need a first Xcode build.
