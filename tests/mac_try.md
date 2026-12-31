[Arty](../README.md) / [Docs](../docs/README.md)

# Trying the Brain on a Real Mac

Everything here is UNVERIFIED on a real Mac until somebody ran it. The tests use stand-ins for `launchctl`, `dscl`, `route`, `arp`, `ifconfig`,
`socketfilterfw`, `sudo` and `brew`. Use a test Mac without anything of value. For each step that differs, write down the whole output.

**The marks.** `ssh`: can be done over ssh alone. `screen`: somebody has to be at the screen of the Mac. `cuts ssh`: the ssh connection ends, for a while or for
good. The steps are in that order, so somebody who has only ssh does as many as possible and loses the connection last. "Back" is the command that undoes a step.

**What you need**

- `ssh -t`, because the questions want a terminal. The computer you come from is on the same network as the Mac and is the "second device".
- Git on the Mac, and an engine with a model that the Mac can reach.
- `ADDRESS` is the Mac's address in the home network, `ROUTER` that of its router, `PORT` its network port (such as `en0`), `KEY` the key for the apps.
  `route -n get default` shows the router as `gateway` and the port as `interface`, `ifconfig PORT` the address.
- `CLI` stands for `sudo /Library/Arty/arty-install`, `FIREWALL` for `sudo /usr/libexec/ApplicationFirewall/socketfilterfw`.
- "Who listens" is `netstat -an -p tcp | grep 8081`. With Arty closed, the only line with LISTEN is `127.0.0.1.8081`. With Arty open there is one for `ADDRESS.8081` too. `*.8081` must
  never be there.
- Run `sudo -v` right before a line that ends in `&`: sudo can't ask for the password there. Let its timer run out before the next such line, or it undoes the next step too early.

## Over ssh: before

| # | How | Do | Expected | Back |
|---|---|---|---|---|
| 1 | ssh | Write the state of now in `~/arty-before.txt`: `sw_vers`, `uname -m`, `fdesetup status`, `FIREWALL --getglobalstate`, `FIREWALL --getblockall`, `FIREWALL --listapps`, `networksetup -listallnetworkservices`, `ls /usr/local/bin /Library /Library/Frameworks /Applications`, `brew list --formula` | A file to compare with at the end. If `fdesetup` says that FileVault is on, the Mac waits at its screen after a restart: count the restarts below as `screen` then | `rm ~/arty-before.txt`, as the very last thing |
| 2 | ssh | If Python 3.12 or newer from python.org is missing: `sudo installer -pkg <the file> -target /`. If the installer of Arty says so later, run the `Install Certificates.command` that it names | `/Library/Frameworks/Python.framework/Versions/Current/bin/python3 --version` | Step 51, only if it was missing |
| 3 | ssh | `git clone https://github.com/drew-codes-things/Arty.git`, `cd Arty`, and switch to the branch under test if it isn't merged | `ls tests/mac_try.md` finds this file | `rm -rf Arty`, after step 50 |
| 4 | ssh | `/bin/bash --version`, `/bin/bash -n install/install.sh`, `sudo ./install/install.sh --dry-run` | Version 3.2 and no words from the second. A numbered list of steps and "nothing was changed". `ls /Library/Arty` finds nothing | Nothing to undo |

## Over ssh: an old install and its update

| # | How | Do | Expected | Back |
|---|---|---|---|---|
| 5 | ssh | `git switch --detach "$(git log --format=%h --diff-filter=A -- brain/home_reach.py \| tail -1)~1"`, `sudo ./install/install.sh`, type `yes` | The version from before this work: "Arty runs at http://127.0.0.1:8081" and a setup code | `CLI remove`; the data goes in step 49 |
| 6 | ssh | On your own computer `ssh -L 8081:127.0.0.1:8081 <the Mac>`, open `http://127.0.0.1:8081/setup` there and finish the pages. Ask Arty something at `/ios/`, the web page that this older version still has | The last page shows the key. Arty answers | `CLI setup` opens the pages again |
| 7 | ssh | `git switch -`, `sudo ./install/install.sh`, type `yes` | "Arty runs at". The key (`CLI key`) is the same. In the browser of step 6 `/ios/` now says that its chats can no longer be opened there, and saves the chat of step 6 as a file. Who listens: `127.0.0.1.8081` only. The update opened nothing | `CLI remove` |
| 8 | ssh | `CLI status` | `answers: yes`, `setup finished: yes`, `reachable from: this machine only`, a process number, "What to do" with "nothing" | Nothing to undo |
| 9 | ssh | `/Library/Arty/arty-install status`, without sudo | "arty-install: run this with sudo", nothing else and no Python error. `echo $?` says 1 | Nothing to undo |
| 10 | ssh | `CLI check`, then `ps -axo user,command \| grep easy_start` | Each home folder with "can't be read". The user is `_arty`, never root. `sh -n /Library/Arty/arty-install` says nothing | Nothing to undo |

## Over ssh: the home network

| # | How | Do | Expected | Back |
|---|---|---|---|---|
| 11 | ssh | On the second device: `curl -m 5 http://ADDRESS:8081/health` | No answer | Nothing to undo |
| 12 | ssh | `CLI reach home`, type `no` | "nothing was changed". Who listens: as before | Nothing to undo |
| 13 | ssh | `CLI reach home`, type `yes` | It names the network and router of `route -n get default` and `arp -n ROUTER`, the state of the firewall, the command that closes it, and at the end "reachable from your home network, at http://ADDRESS:8081" | `CLI reach machine` |
| 14 | ssh | Who listens, then `CLI status` | `127.0.0.1.8081` and `ADDRESS.8081`. This also shows that `arp` and `ifconfig` run inside the sandbox | Nothing to undo |
| 15 | ssh | On the second device: step 11, then `curl -m 5 http://ADDRESS:8081/v1/models` without and with `-H "Authorization: Bearer KEY"` | `ok`, then 401, then a list. If nothing comes and the firewall is on, go on with step 34 | Nothing to undo |
| 16 | ssh | IPv6: `netstat -an -p tcp \| grep 8081 \| grep tcp6` on the Mac. On the second device `curl -g -m 5 "http://[ADDRESS6]:8081/health"`, with an `inet6` address of `ifconfig PORT` that doesn't start with `fe80` | No line, no answer | Nothing to undo |
| 17 | ssh | Another router with the same address. Only if your computer is in the Mac's own range, or ssh ends here. First the way back, by itself after two minutes: `sudo nohup sh -c 'sleep 120; arp -d ROUTER' >/dev/null 2>&1 &`. Then `sudo arp -d ROUTER; sudo arp -s ROUTER 0a:00:5e:00:53:02`, wait 10 seconds, who listens, `CLI status` | `127.0.0.1.8081` only. "this machine only at the moment, because this Mac is not on that network now" | `sudo arp -d ROUTER`; within 15 seconds `ADDRESS.8081` listens again |
| 18 | ssh | Connections that are open: on the second device `nc ADDRESS 8081`, type nothing. On the Mac `netstat -an -p tcp \| grep 8081 \| grep ESTABLISHED` shows it. Then step 17 again, right away: the brain ends a connection without words by itself after 60 seconds | Within 10 seconds of the `arp` line `nc` ends and the line is gone | `sudo arp -d ROUTER` |
| 19 | ssh | The same with a long answer: on the second device `curl -N http://ADDRESS:8081/v1/chat/completions -H "Authorization: Bearer KEY" -H "Content-Type: application/json" -d '{"model": "Arty", "stream": true, "messages": [{"role": "user", "content": "Tell me a long story"}]}'`, and step 17 while Arty writes. The engine has to be in the home network, or it is cut off too | The answer stops within 10 seconds. `CLI status` still says `answers: yes` | `sudo arp -d ROUTER` |
| 20 | ssh | `sudo ./install/install.sh`, type `yes`, then who listens | An update keeps it open | `CLI reach machine` |
| 21 | ssh | Leave the Mac alone for an hour, then `sudo grep "no longer listens" /Library/Arty/log/arty.log` | No line from that hour: the door doesn't open and close by itself | Nothing to undo |
| 22 | ssh | `CLI reach machine`, who listens, step 11 | `127.0.0.1.8081` only, no answer | `CLI reach home` |

## Over ssh: optional parts

| # | How | Do | Expected | Back |
|---|---|---|---|---|
| 23 | ssh | Without Homebrew: `CLI parts sound` | Homebrew isn't there and nothing was changed. No question, no download | Nothing to undo |
| 24 | ssh | If you want the next steps: install Homebrew as an ordinary user, the way [brew.sh](https://brew.sh) says. Then `CLI parts` | Three parts, "already here" or "not known" | Homebrew's own uninstall script, only if step 1 didn't list it |
| 25 | ssh | `CLI parts sound`, type `no` | "nothing was changed". `ffmpeg` isn't in Homebrew's `bin`, unless it was before | Nothing to undo |
| 26 | ssh | `CLI parts sound documents pictures`, type `yes` | Homebrew's own words, then "Done". It doesn't refuse because of root and asks nothing. The files in its folder still belong to you. An Intel Mac may build for hours | `brew uninstall ffmpeg poppler ghostscript tesseract imagemagick`, `brew autoremove`, without what step 1 listed |
| 27 | ssh | `CLI status`. In a chat through the tunnel of step 6: a PDF, a photo of a page with text and a short sound file | The three parts "here". Arty reads all three. If not, look in the log for "isn't installed" or a refusal of the sandbox | Delete the chat |

## Over ssh: trouble

| # | How | Do | Expected | Back |
|---|---|---|---|---|
| 28 | ssh | `sudo launchctl bootout system/home.arty.brain`, then `CLI status` | "the service does not run", with the command of the installer | `sudo ./install/install.sh` |
| 29 | ssh | `sudo launchctl disable system/home.arty.brain`, step 28 again | "somebody switched the service off" | `sudo ./install/install.sh`, which switches it on too |
| 30 | ssh | A cut-off install: `sudo ./install/install.sh`, type `yes`, press Ctrl+C one or two seconds later. Then `CLI status`, and `CLI reach home` | "arty-install: stopped". Either "the last run was cut off", and `reach home` refuses with the same reason, or "the service does not run", when it was cut before the first change | `sudo ./install/install.sh`, then `status` says "nothing" and the chat is there |
| 31 | ssh | A cut-off opening: `CLI reach home`, type `yes`, press Ctrl+C one second later, then `CLI status` | "the last run was cut off", or the service doesn't run | `sudo ./install/install.sh`, then `CLI reach machine` |
| 32 | ssh | `CLI reach home`, then `CLI remove`, type `yes`, who listens | The data stays. `brew uninstall` and the firewall are named. Nobody listens | Step 33 |
| 33 | ssh | `sudo ./install/install.sh`, who listens, `CLI status` | The chat is back. `127.0.0.1.8081` only and the parts "not here": both need a new yes | `CLI remove` |
| 34 | ssh | `CLI reach home`. The firewall, with the way back first: `sudo nohup sh -c 'sleep 300; /usr/libexec/ApplicationFirewall/socketfilterfw --setglobalstate off' >/dev/null 2>&1 &`. Then `FIREWALL --setglobalstate on` and step 15 | Note if it works without a question. If it doesn't: `FIREWALL --add` and `FIREWALL --unblockapp` with the program that `reach home` named, then step 15 works | `FIREWALL --remove <that program>`, `FIREWALL --setglobalstate` with the state of step 1 |
| 35 | ssh | `CLI remove --data`, before the terminal has full disk access. Skip it if ssh already has that right: then it would ask to delete | It says how to give that right. Nothing was deleted | Nothing to undo |

## At the screen

| # | How | Do | Expected | Back |
|---|---|---|---|---|
| 36 | screen | Sign in, switch the firewall on (System Settings, Network, Firewall), `CLI reach machine`, `CLI reach home`, step 15 | Note whether macOS asks about "Python" and whether the answer Allow is enough | Take "Python" off the list under Options, and the firewall as in step 1 |
| 37 | screen | Switch a VPN on, then who listens and `CLI status` | Still the home network, or "this machine only at the moment". Never `*.8081` | Switch the VPN off |
| 38 | screen | Two cards: connect the Mac by cable and Wi-Fi to the same network, wait 10 seconds, who listens | One home address besides `127.0.0.1.8081`. `CLI status` names the same one | Take the second one away |
| 39 | screen | Two cards on two networks: the home network on one, any other on the other. Who listens, and from a device on the other network `curl -m 5` to the Mac's address there and to `ADDRESS` | Only the home address listens. No answer from the other network | Take the second one away |

## What cuts ssh

Open Arty first (`CLI reach home`). Each step says whether the connection comes back by itself. With the firewall blocking all, or away from the network, only the
timer in the step brings it back, so start the whole line at once.

| # | How | Do | Expected | Back |
|---|---|---|---|---|
| 40 | cuts ssh | Two cards on the same network again: `sudo networksetup -setnetworkserviceenabled "<the one that ADDRESS is on>" off`, wait 15 seconds. ssh to the other address goes on | The other address listens, the old one doesn't | The same with `on` |
| 41 | cuts ssh | Block all, for one minute: `sudo nohup sh -c 'F=/usr/libexec/ApplicationFirewall/socketfilterfw; $F --setblockall on; /Library/Arty/arty-install status > /tmp/arty-block.txt; sleep 60; $F --setblockall off' >/dev/null 2>&1 &`. On the second device step 11 meanwhile | Comes back by itself. No answer meanwhile. If the firewall was on, `/tmp/arty-block.txt` has "blocks all incoming connections" under "What to do" | `FIREWALL --setblockall off`, `sudo rm /tmp/arty-block.txt` |
| 42 | cuts ssh | Away and back: `sudo nohup sh -c 'networksetup -setnetworkserviceenabled "<the service>" off; sleep 30; netstat -an -p tcp > /tmp/arty-away.txt; networksetup -setnetworkserviceenabled "<the service>" on' >/dev/null 2>&1 &`, with an open `nc ADDRESS 8081` from the second device | Comes back by itself. In the file `127.0.0.1.8081` only, and no line with ESTABLISHED for 8081. 15 seconds after the way back who listens shows `ADDRESS.8081` again | `sudo networksetup -setnetworkserviceenabled "<the service>" on`, `sudo rm /tmp/arty-away.txt` |
| 43 | cuts ssh | `sudo shutdown -r now`, don't sign in, wait two minutes, step 15, who listens | Comes back by itself without FileVault. Open as before | `CLI reach machine` |
| 44 | cuts ssh | Sleep: `sudo pmset relative wake 1800; sudo pmset sleepnow`. After half an hour step 15 | Comes back by itself, if this Mac can wake by a timer. Open as before | Wake it by hand |
| 45 | cuts ssh | At the screen: connect to another network, such as a phone's hotspot. After 10 seconds who listens and `CLI status` | `127.0.0.1.8081` only. "this machine only at the moment", with the reason. If you can, also with a router that has the same address and range | Step 47 |
| 46 | cuts ssh | At the screen, still on that network: restart, then who listens | `127.0.0.1.8081` only | Step 47 |
| 47 | cuts ssh | At the screen: go back to the home network, wait 15 seconds, who listens | Open again without a command. ssh works again. Remove the hotspot from the known networks | `CLI reach machine` |

## Leave the Mac as it was

Without somebody at the screen, step 48 can't be done, unless ssh had the right before. Then run `CLI remove` instead of step 49, and write down that `/Library/Arty/data`, the list
`/Library/Arty/install.json` and the account `_arty` are still there.

| # | How | Do | Expected | Back |
|---|---|---|---|---|
| 48 | screen | Note how the switch stands. System Settings, General, Sharing, the (i) beside Remote Login: switch on "Allow full disk access for remote users". Sign in anew over ssh. In the Terminal app it is Privacy & Security, Full Disk Access, Terminal | The switch is on | Step 52 |
| 49 | ssh | `CLI remove --data`, type `delete my data`. If the program is removed already: `sudo ./install/install.sh remove --data` | "Arty is removed." | It can't be undone: the chats, settings and keys of this test are gone |
| 50 | ssh | `ls /Library/Arty /Library/LaunchDaemons/home.arty.brain.plist`, `dscl . -read /Users/_arty`, `dscl . -read /Groups/_arty`, `sudo launchctl print system/home.arty.brain`, who listens | None of them is there. Only the empty `/private/var/run/arty-install.lock` until the next restart | Nothing to undo |
| 51 | ssh | Go through the column "Back" of steps 2, 3, 24, 26 and 34. If Python was missing before: `sudo rm -rf` for its own `/Library/Frameworks/Python.framework/Versions/<version>` and `/Applications/Python <version>`, and its links in `/usr/local/bin`. Look at each with `ls -l` first | The lists of step 1, made again, are the same | Step 2 brings Python back |
| 52 | screen | Take the full disk access back: the switch of step 48 as it was before | `sudo ls "/Library/Application Support/com.apple.TCC"` in a new ssh session says "Operation not permitted", if it was off before | The switch of step 48 |
| 53 | ssh | `sudo -k`, `rm ~/arty-before.txt` | The Mac is as it was | Nothing to undo |

## What only a real Mac can show

- Whether `arp` and `ifconfig` may run inside the sandbox of the service and still tell the router's hardware address (steps 13 and 14).
- What the firewall does with a service that nobody can answer a question for (steps 34 and 36).
- How fast macOS forgets a router after a change of network, and after sleep (steps 42 to 47).
- Whether Homebrew works when `sudo -u` starts it for its owner, and what it still offers for an Intel Mac (step 26).
- Whether the programs of Homebrew run inside the sandbox (step 27).
- Whether macOS takes an entry of `arp -s` for a router (step 17). If not, only steps 42 and 45 show a changed network.
- Apple Silicon: the test Mac is an Intel Mac, so `/opt/homebrew` stays untried until a newer one runs this list.
