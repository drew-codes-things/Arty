[Arty](../README.md) · [Documentation](README.md)

# Watchers and quiet hours

Arty can keep an eye on things for you and stay silent when you want it to. Both are set up in the phone and desktop
apps (More, then **Quiet hours** and **Watchers** on the phone; **Quiet hours and watchers** in the tray menu on the
computer) and are kept on Arty's server, so every app shows the same settings. They are separate from the watchers you
ask for in chat (page, price and server watchers, see [Background jobs](background-jobs.md)).

## Watchers

A watcher checks one thing every so often and tells you only when it changes from fine to failing, and again when it is
fine. It never repeats itself while nothing changes.

| Watcher | What it checks |
|---|---|
| Model server answers | The address you give (the server's own web address). Fine while it answers without a server error. |
| CI run passes | The latest finished run of a public GitHub repository (owner/name), or of one workflow file. If GitHub will not say, the check reads "couldn't check" and nothing changes. The notice names only the result. |
| Scheduled jobs are running | Your background jobs. Failing while one is failing or has paused itself after failures. |
| Replies are not too slow | The typical speed of the last replies, in tokens a second, against the limit you set. |
| Graphics memory has room | How much of the graphics memory Arty may use is taken, against your percent limit. |
| Answer-later queue is short | How many questions and chats are waiting, against your limit. |
| Disk has room | How full the disk holding Arty's data is, against your percent limit. Always urgent. |

Limits that keep it quiet and safe:

- Each kind has a shortest time between checks (5 minutes, 10 for the CI run, jobs and disk checks). Arty refuses
  anything faster and says so.
- At most 10 watchers and 60 checks an hour by default (settable in `brain.json` under `watchers`, never above 20 and
  120). Adding a watcher that would go over the hourly total is refused, so use a longer interval or pause another.
- After telling you about a change, a watcher waits 30 minutes (`cooldown_minutes`, at least 5) before the next notice, so
  a flapping server cannot flood you. If it changed again meanwhile, you hear the state it ended in once the wait is up.
- Watchers only read. Every request is a plain `GET`; they never restart, fix, send or change anything, and they never follow a redirect, they refuse addresses such as cloud metadata and link-local ones, and what a server says back is
  never put in the notice, only fine, failing or couldn't check and the kind of HTTP answer.

## Quiet hours

Pick the days, the start and end time and your time zone. While quiet hours apply, Arty holds its notifications and
sends them as one summary when they end. Overnight times such as 22:00 to 07:00 work, and the window follows summer time
changes in your zone. A window that starts on Friday evening ends on Saturday morning.

These alerts are never held (the list is fixed and shown in the Quiet hours screen):

- Arty needs your decision: an urgent Allow card, or a safety refusal that needs you.
- A server or service you rely on goes down.
- A backup failed.
- The disk is nearly full.
- A watcher you marked **Urgent** starts failing.

Anything else Arty sends as urgent also goes through, and reminders you set yourself arrive on time. Everything else waits and arrives after quiet hours: notices with buttons (such as an Allow card) are delivered unchanged,
the rest as one summary. The apps' own per-category notification switches still work on top of this.

## Where it lives

`brain/quiet_hours.py` (settings, the hold and the summary), `brain/owner_watchers.py` (entries, limits, state changes
and the runner), `brain/watcher_checks.py` (the read-only checks), `brain/speed_log.py` (recent reply speeds). The
routes are in [the API](API.md#watchers-and-quiet-hours).
