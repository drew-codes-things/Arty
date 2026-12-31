[Arty](../README.md)

# Arty Documentation

Guides and reference for Arty. Each app and part also has its own README in its folder (see [the parts](../README.md#the-parts)).

## Guides

| Page | What it covers |
|---|---|
| [Installing Arty the easy way](easy-install.md) | The brain on an ordinary Linux machine, a Mac or Windows with one command, or in Docker, and the setup pages |
| [Setting up Arty](setup.md) | Requirements, installing the brain, provisioning, deploying, your devices, and the settings for your own servers |
| [Using Arty](using-arty.md) | Chatting, models, pictures, approvals, documents, memory, where things live, and safety notes |
| [How Arty works](how-it-works.md) | Which app talks to what, and where ArtyEngine fits |
| [Reading files, spreadsheets and the camera](reading-files-and-the-camera.md) | PDFs, Word files, exact spreadsheet sums, photos, and the webcam and phone camera |
| [The live camera](live-camera.md) | Off by default: Arty watches through a phone or webcam while you talk; the question, the red sign, what is kept and what it can't do |
| [Talking at the same time](talking-at-the-same-time.md) | An experiment, off by default: a voice that listens and talks at once; what it may do, the models compared, and the trial on a rented card |
| [Making pictures](image-making.md) | "Draw me a boat": what Arty draws, what it never draws, the checks every picture passes, and how to set it up |
| [Scoring everyday tasks, websites and the voice](scores.md) | The measures you run by hand, with a benchmark for any assistant: how, what the results mean and what they miss |
| [Learning from failed tasks](learning-from-failures.md) | Training a small tool-calling add-on on your own failed tasks: choosing them, training, the score before and after, and the way back |
| [Trying the shared room in private](private-room.md) | A test room on this machine only: how to run it, what its table proves and what it doesn't |
| [Features](features.md) | The full list of what Arty does |
| [Background jobs](background-jobs.md) | Watchers, the daily briefing, inbox tidy, digests and check-ins: what to ask, the limits and what they may never do |
| [Plugins](plugins.md) | Adding tools and skills somebody else made: the card, what a plugin may touch, and how to write one |
| [Watchers and quiet hours](watchers-and-quiet-hours.md) | Arty watching model servers, CI runs, jobs and bottlenecks for you, and staying silent at the hours you choose |
| [Where Arty stands](product.md) | Who it is for, what it needs, what is missing, and what the next version has to finish |
| [Limitations](limitations.md) | What to know before relying on it |
| [What is in the repository](repository-layout.md) | Every folder and what it is for |
| [How much memory Arty Desktop uses](desktop-memory.md) | Measuring the desktop app part by part, and when a move to the system's own web view would be worth it |
| [Tested on](tested-on.md) | The hardware and software Arty was run on, test results and how to run the tests |

## Connecting

| Page | What it covers |
|---|---|
| [Connecting a phone](connecting-a-phone.md) | The setup code, or typing the address and keys in |
| [80 phone screens](phone-screens.md) | What Arty does with 80 made-up screens of other apps, and why |
| [Connecting a Quest headset](connecting-a-headset.md) | The headset setup code, and the long key instead |
| [Linking Arty through Cloudflare](cloudflare.md) | Reaching Arty away from home, behind Cloudflare Access |
| [Arty, Arty CLI and starfire.ai](arty-cli-and-starfire.md) | How the three projects work together and how to link them |
| [Passing coding jobs to ArtyCode](coding-with-artycode.md) | Off by default: Arty hands a coding job to ArtyCode after your yes, follows it and reports back |
| [Linking Arty Desktop to starfire Desktop](desktop-starfire-link.md) | Pairing with a 6 digit code, the Allow cards and window screenshots |
| [Grading a website](website-grading.md) | Two scores for a page you name: how it looks and what works. Off until you switch it on |
| [Arty's own browser, screen control and quizzes](desktop-control.md) | The browser Arty runs itself, controlling the screen, and quiz help |
| [Changing settings in the apps](settings-in-apps.md) | Models, rules and connections in the apps, what stays on, undoing a change, and what only the file can change |
| [Online models](online-models.md) | Adding a model that runs on an online service, its monthly spending limit, and what happens when it or the home model is down |
| [Email, Starfire Calendar and Starfire Drive](acting-in-your-apps.md) | Sending email, changing your Starfire Calendar app and saving to your Starfire Drive app, each only after your yes |
| [Reading the web and checking prices](reading-the-web.md) | Reading pages on its own, price checks, and what stays behind an Allow card |

## Reference

| Page | What it covers |
|---|---|
| [The Arty API](API.md) | Every route the apps and your own code can call |
| [Showing the steps of a reply](steps.md) | What an app does to show Arty's timeline while it thinks and after |
| [Who can run Arty's tools](tools-trust-boundary.md) | Which routes need a key, and what the checks do and do not cover |
| [Which program holds which key](keys.md) | Every key, what its holder could do with it, and the key proxy that keeps five of them out of the tools' reach |
| [What each tool may touch](tool-sandbox.md) | The folders, web addresses and programs each tool is allowed, and how the brain enforces them |

## Release notes

| Release | Notes |
|---|---|
| 1.9.1 | [12 December 2026](release-notes-2026-12-12-1.9.1.md) |
| 1.9.0 | [10 December 2026](release-notes-2026-12-10-1.9.0.md) |
| 1.8.0 | [27 November 2026](release-notes-2026-11-27-1.8.0.md) |
| 1.7.0 | [26 November 2026](release-notes-2026-11-26-1.7.0.md) |
| 1.6.1 | [21 November 2026](release-notes-2026-11-21-1.6.1.md) |
| 1.6.0 | [21 November 2026](release-notes-2026-11-21-1.6.0.md) |
| 1.5.8 | [19 November 2026](release-notes-2026-11-19-1.5.8.md) |
| 1.5.2 | [13 November 2026](release-notes-2026-11-13-1.5.2.md) |
| 1.5.1 | [13 November 2026](release-notes-2026-11-13-1.5.1.md) |
| 1.5.0 | [13 November 2026](release-notes-2026-11-13.md) |
| 1.4.0 | [12 November 2026](release-notes-2026-11-12.md) |
| 1.3.0 | [11 November 2026](release-notes-2026-11-11.md) |
