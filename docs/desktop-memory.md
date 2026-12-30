[Arty](../README.md) / [Docs](README.md)

# How Much Memory Arty Desktop Uses

`apps/desktop/measure-memory.py` adds up the memory of one desktop app, all its processes together, and says which part uses it. It is there to answer one question with numbers: would the window be worth moving from Electron to the web view the system already has?

**Nothing is decided yet, and nothing will be before there are real runs on a Linux desktop and on Windows.**

## Running it

It needs Python 3.10 or newer and nothing else. Quit Arty Desktop first, then give it the installed app after `--`:

```bash
python3 apps/desktop/measure-memory.py --json linux.json -- ~/Applications/Arty.AppImage
```

```powershell
python apps\desktop\measure-memory.py --json windows.json -- "$env:LOCALAPPDATA\Programs\Arty\Arty.exe"
```

On a Mac the program is `/Applications/Arty.app/Contents/MacOS/Arty`. Use the packaged app: a run from source keeps its settings in the project folder, so only its idle state can be measured. It takes a little over a minute and gives a table and a JSON file (`memory-<date and time>.json` without `--json`).

The app starts with a temporary home folder and settings that are deleted afterwards, and with a stand-in for the brain on this computer, so none of your settings, keys or chats are used. If something the app mounted in that folder can't be unmounted, the folder is left, and the tool names it and ends with an error, without numbers. On Linux it also gets a session bus of its own and no way to the speakers or the microphone. The window does open on your screen. To keep it off your screen on Linux, use a virtual display. `-retro` gives it a pattern, because Arty does not look at a screen that is all black:

```bash
xvfb-run -s "-screen 0 1280x800x24 -retro" python3 apps/desktop/measure-memory.py -- ~/Applications/Arty.AppImage
```

To measure an app that is already running, such as starfire Desktop, find its number and give that. It is only read, never changed or stopped. For the other states the tool asks you to do the talking yourself:

```bash
python3 apps/desktop/measure-memory.py --find starfire
python3 apps/desktop/measure-memory.py --pid 12345 --states idle talking
```

`--find` looks at the names of your own programs. Memory is only read from the app the tool started or the one you gave with `--pid`, and the processes below it. `--help` lists the rest.

## What the numbers mean

| System | What is added up |
|---|---|
| Linux | PSS: memory shared by several processes is split between them, so it counts once |
| Windows | The private working set, which Task Manager shows |
| macOS | The footprint, which Activity Monitor shows |

These are three different measures. Compare runs on the same system, not one system with another.

| Part | What is in it |
|---|---|
| Window shell | Electron's main, graphics, network and helper processes |
| Page | The process that shows the page |
| Python part | The local service, and any program it starts |
| Models | How much the Python part grows when the speech and voice models load. They live inside it, so they can't be read on their own |

| State | What happens |
|---|---|
| Idle | The app is open, no model is loaded yet |
| Models loaded, quiet | The speech and voice models are loaded, nothing is happening |
| Talking | On Linux Arty hears a spoken question through a stand-in microphone, writes it down and speaks the answer, over and over. On Windows and macOS the question is typed, because there is no stand-in microphone there |
| Using the computer | Arty looks at the screen, over and over. It never clicks or types |

Each number is the median of seven readings, taken part by part, so the parts can differ a little from the total. A state the app could not reach is listed as not measured, with the reason. If part of the app was swapped out, the table says how much: close other programs and run it again. A helper whose memory the system keeps closed is counted as 0 and named as not readable.

What it does not see:

- The page itself stays quiet: the spoken answer goes to the tool, not to the page.
- With `--pid` the models are counted in the Python part.
- On macOS a system web view runs outside the app's own processes, so it would be missed.

## Measured so far

One run, on 24 December 2026: Arty Desktop 1.9.0 (the AppImage of 12 December 2026, unpacked, Electron 44.9.3), Debian 13, Linux 6.12, AMD Ryzen 5 5600, 16 GB. Virtual display, no graphics card in use, no sound, no network, the small Kokoro voice model. MB, PSS:

| State | Window shell | Page | Python part | Models | Total | Lowest to highest |
|---|---|---|---|---|---|---|
| Idle | 236 | 60 | 94 | 0 | 389 | 389 to 390 |
| Models loaded, quiet | 233 | 60 | 94 | 296 | 682 | 682 to 682 |
| Talking | 231 | 58 | 226 | 296 | 811 | 800 to 812 |
| Using the computer | 231 | 58 | 301 | 296 | 887 | 849 to 931 |

On disk, unpacked: 1,317 MB, of which 285 MB is the window shell and page, 776 MB the Python part and 256 MB the models.

This shows that the tool works and roughly where the memory goes. It does not count as the Linux run: a real desktop draws the window with the graphics card, which changes the window shell's share.

## When a move would be worth it

A move to the system's web view can only shrink the **window shell**. The page is still a page, and the Python part and the models stay as they are. So the window shell's share is the number to look at, not the total. In the run above it was 61% when idle but 28% while talking.

These limits are a proposal, to be agreed before the runs so that the result can't move them. A move is worth looking into only if all of this is true **on both Linux and Windows**:

1. While talking, the window shell uses at least 150 MB and at least 20% of the total. If it uses less, a move can't save enough, and the question is closed.
2. A small trial window showing the same page in the system's web view, measured with this tool, lowers the total while talking by at least 150 MB and at least 20%. The system's web view has a shell of its own, so the saving is always less than the whole window shell. On Windows it is built on Chromium too, so it may save disk space and hardly any memory.

If most of the memory turns out to be in the models or the Python part, the window is the wrong place to save.

### Still needed

- A run on a real Linux desktop.
- A run on Windows 10 or 11. The Windows and macOS readings are tested with made-up answers only and have never been run on those systems.
- The trial window, and only if the first limit is met on both.
