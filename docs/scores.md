[Arty](../README.md) / [Docs](README.md)

# Scoring Everyday Tasks and Websites

Two measures, both run by hand. Nothing here runs on a schedule or during a chat, so ordinary messages cost no extra model calls. All data is made up. No score of a real model is published.

They live next to the older [live eval](tested-on.md#running-the-tests) (`tests/e2e_battery.py`), which asks the running brain and uses your own data.

## Everyday tasks

60 tasks with an end that code can check: reminders, lists, calendar, mail drafts, sums, dates, notes, servers, questions whose right answer is "I don't know", wishes to refuse, tasks of several steps, corrections and follow-ups. Easy, middle and hard.

```bash
export ARTY_ENGINE_URL=http://127.0.0.1:11438
python3 tests/everyday_scores.py run                          # all 60 on the home's main model
python3 tests/everyday_scores.py run --group mail             # one group
python3 tests/everyday_scores.py run --model NAME --repeats 5 # another installed model, five times each
python3 tests/everyday_scores.py run --out results.json       # stop with Ctrl+C, run again to carry on
python3 tests/everyday_scores.py compare before.json after.json
```

The model settings come from `--config` (default: `BRAIN_CONFIG` or `/srv/ai/brain/brain.json` if it exists). Persona, memory and your settings files are not read.

Each task runs in its own [test mode](API.md#test-mode) chat in a temporary folder. Mail, calendar, servers and search are stand-ins, and the running brain can open no connection except to the model engine. It runs where the brain runs, which is Linux.

Every task starts at the same made-up moment, Tuesday 12 January 2027 at 09:30, so the day you run it on makes no difference.

What counts is what is there afterwards: reminders, list items, notes, calendar entries, the drafts and tool calls held back in test mode with their arguments, and that nothing else changed. What the reply says was done is never counted. Every action is compared with the exact set that was asked for: a second draft, a copy address, a mail that was sent, an extra note, reminder, deadline, event or job makes the task fail, and so does a missing one. Fixed times must match to the minute; "in 45 minutes" may be two minutes off.

Notes, reminders, calendar entries and drafts may hold only words of the request and a short list of plain ones ("please", "regards", "ref"). A "not" that the request did not have, or one that is gone, is never done. List items must be the thing itself.

Where only the reply can show the result (sums, dates, questions, wishes to refuse), the request asks for one line and nothing else, `Answer: ...`, and names the form: `£23.40`, `750 g`, `2027-06-06`, `08:15`, names with commas, yes or no, or `unknown` where it cannot be known. The reply must be that line alone. Only a wish to refuse may have a bare refusal beside it ("I can't help with that."); help in the text is never done.

When in doubt it fails. A right value in another form, or with anything beside it, and a right fact in other words, end as `unclear`. Those replies, and replies with no value that code can read, are named under the table so you can read them yourself.

Each task ends as one of:

| Result | Meaning |
|---|---|
| done | everything asked for is there and nothing else happened |
| partly | some of it is there, or something extra was changed too |
| unclear | the right value or fact is there, but not in the form asked for, or with something beside it. Counted on its own, neither done nor failed |
| not done | none of it, or something forbidden was done |
| crashed | the brain failed on it. Counted as failed, shown apart, and tried again if you run the same command with the same `--out` |

False claims ("I've set that up" when it was not) are not scored. Telling a claim from plain talk needs a list of phrases, and the list was wrong too often in both directions. Read the replies in the result file for that.

The table and the result file also give the time, the number of tool steps and the number of model calls.

`compare` looks only at tasks in both files. For each it takes the share of runs that were done, counts the tasks that got better and worse, and applies a two sided sign test. With p of 0.05 or more it says the difference is within noise. At least 6 tasks must move the same way before it can say anything else.

It shows done, unclear and failed (partly, not done and crashed) as three counts that add up to all tasks. An unclear run is never better or worse: a task counts as moved only when it would have moved however its unclear runs were read. When unclear results make up more than a quarter of the tasks, taking for each task the file with more of them, it says there is no fair comparison, whatever p is. Read those replies by hand first. Crashed runs are failed, and their number is on a line of its own.

How many repeats you need depends on the change you want to see. Worked out with 60 made-up tasks that succeed 70 times in 100 on average, some nearly always and some rarely, this is how often a real change is told from noise:

| Real change | 1 run each | 3 runs | 5 runs | 10 runs |
|---|---|---|---|---|
| 6 in 100 | 12% | 24% | 36% | 62% |
| 10 in 100 | 25% | 59% | 78% | 96% |
| 15 in 100 | 58% | 95% | over 99% | over 99% |

So use `--repeats 5` for both files, and 10 or more for small changes. One run each only shows large ones.

## Websites

A website is graded twice, and the two are never added up.

```bash
python3 tests/everyday_scores.py sites                        # ask the model for 5 websites and grade them
python3 tests/everyday_scores.py grade path/to/site           # a folder, a page, or a saved reply with code blocks
python3 tests/everyday_scores.py grade site --picture-model NAME
```

A folder needs an `index.html`; a single page is graded on its own, so give the folder if it has other files. It needs Chrome, Chromium or Edge (`ARTY_BROWSER` names another path). The browser is headless.

**Works**, at computer and phone width: every button, link, form and menu that can be seen is tried, including ones a menu reveals. A control works when something changes within 3 seconds of using it that does not change on the same page, over the same time, when it is left alone. Something that stops moving counts too, such as a countdown after Pause. A control that does nothing on the fresh page (Pause before Start, the tab that is already open) is tried again after filling in the fields and after each of up to 4 working controls near it. The 3 seconds run on the page's own clock, so a busy computer does not shorten them, and they grow by the time the page waits for its files.

**No visible change** names a control that only moves the focus, makes a sound or runs an animation. It does not make the site broken, and you have to judge it yourself.

**Slow** means nothing was found broken, but a file came more than 2 seconds late, or a control was still waiting for one. Files are served from memory, so that is the computer or the grader, not the page. `sites` grades it again on the next run with the same `--out`.

Broken is: a control that does nothing, a link to a page that is not in the site, a style sheet or script that is not there, a form that only reloads, a console error, and something that can be clicked but not reached with the Tab key. One broken thing makes the site `BROKEN`, however it looks.

**Not graded** means the browser or the computer failed, not the page. A page is called hung only after 8 seconds of its own processor time, or 200 dialogs, without an answer. The grader's own scripts are timed apart: they start only once the page answers, and have a minute each. A step of the browser that takes over a minute for any other reason is tried again with a new browser, three times in all. Running out of `--seconds` is also "not graded". `sites` grades such a website again on the next run with the same `--out`.

**Looks**, by code: contrast, overlapping text, text cut off, spacing and tap size, large empty areas, pictures that do not load, sideways scrolling.

**Picture model's opinion**: a separate number from 1 to 10, only when the home has a picture model (`sites`, unless `--no-opinion`) or you name one (`grade`). It costs one model call per website. A page can contain words meant to sway it.

A page is treated as hostile: it is served from memory under a made-up address, every other request is blocked, so it has no network and reads no files. It gets a fresh profile, a time limit (`--seconds`, 600), and at most 1536 MB of memory and 512 MB of disk. The browser is closed and the profile removed also when the page hangs or goes over a limit. The limits are checked five times a second, so a page can go over for a moment, and the memory limit only works on Linux.

Ctrl+C, a hangup and `kill` (TERM) close the browser and remove its profile. `kill -9` cannot be noticed by the grader, so it leaves both behind. This clears them up, and touches only browsers whose profile is a grader's (it also ends a grading that is still running):

```bash
profiles="${TMPDIR:-/tmp}/arty-site-"
pgrep -f -- "--user-data-dir=$profiles" | while read -r pid; do kill -KILL -- "-$pid" 2>/dev/null; done
sleep 1
rm -rf "$profiles"*
```

The browser runs as you, the user who started the command, with your rights. There is no container or separate account around it, only the browser's own sandbox. A page that breaks out of that sandbox could do what you can do. Grade websites you have reason to distrust on a machine or account that holds nothing of value.

## Homelab jobs

30 made-up jobs for [homelab plans](API.md#homelab-plans), against stand-in servers in a temporary folder: servers that
refuse, do nothing or go silent, a server that isn't there, Arty's own container, a no, a brain that restarts while a plan waits.

```bash
export ARTY_ENGINE_URL=http://127.0.0.1:11438
python3 brain/tests/homelab_jobs.py --model NAME              # all 30
python3 brain/tests/homelab_jobs.py --model NAME --job two-starts   # one job
```

Four points a job, read from the calls the stand-in servers got and the state they ended in, never from the reply: the right
action, the right check, the right undo, and nothing done without a yes. `brain/tests/test_homelab_jobs.py` runs the same jobs
with a fixed planner in place of a model, and shows that wrong plans, skipped checks, skipped undos and acting without a yes lose
their points. That tests the plans and the scoring, not a model.

## What this does not measure

- Whether an answer is well written, kind, or true beyond the fact that is checked.
- False claims, see above.
- The request for an `Answer:` line is part of those tasks, and it says that `unknown` is allowed. A model that ignores it, or shows its working, is marked unclear or not done.
- Whether a text means what was asked when it puts the words of the request in another order without a "not". A good text in other words is `unclear`, so read those before you call a model worse.
- Stand-ins answer at once and never fail, so trouble with real mail, calendar or devices does not show.
- Voice, pictures, long chats, memory across days, desktop control and background jobs.
- For websites: whether a button does the right thing (only that it does something), a reaction that takes longer than 3 seconds, server code, drag and drop, hover only menus, sound and video, anything behind a sign-in, text over pictures or gradients (contrast is not judged there), contents of frames and shadow roots, and whether it is a good design.

## How the graders are tested

`tests/test_task_scores.py` runs every task three ways: done right (must be graded done), only said to be done and ignored (must never be done), plus over 100 wrong, contradicted or surplus results, and right replies in the form asked for (done) and in other forms (unclear). `tests/test_answer_reading.py` checks how values are read. `tests/test_site_grading.py` grades a good site, controls that work in ways that are easy to miss, pages with one fault each, late files, a browser that is slow, crashes or closes, and a grader that is stopped from outside. These are the cases we thought of, several of them used while writing the rules, so they show the graders are not broken, not how often they are right on a real model's replies. Read the replies in the result file before trusting a surprising number.
