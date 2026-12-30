[Arty](../README.md) / [Docs](README.md)

# Learning From Failed Tasks

Saved [failed tasks](API.md#saved-failure-cases) can train a small add-on (a LoRA adapter) that makes a **small** model better at calling tools. You start every step by hand, on your own computer. It is off by default, the brain never starts any of it, and nothing leaves the machine.

It has been tested with a stand-in trainer only. No real model has been trained with it yet.

**The main model can't be trained.** Its weights are packed for running, like those of every model the engine pulls. You need the original weights of a small model, up to 4 billion, in a folder.

## 1. Choose the tasks

Turn it on in `brain.json`:

```json
"learn_from_failures": true
```

Run these on the server, as the account the brain runs as. If that service sets `BRAIN_CONFIG`, `BRAIN_DB` or `FAIL_CASES_DIR`, set them here too:

```bash
cd /srv/ai/brain
python3 failure_lessons.py list      # what can be used, and why the rest can't
python3 failure_lessons.py review    # see each task in full: approve, remove or decide later
python3 failure_lessons.py export    # write the two files
python3 failure_lessons.py clear     # delete the export and your decisions
```

- Only tasks whose right answer you confirmed are used. The seed cases never are. A task whose answer names no call can't be scored, because a bare refusal would pass it, so it is left out.
- **Guests' words are never used.** Left out are replies from shared chats, messages you passed on, tasks from a chat where someone else spoke, and every task where the chat history no longer shows who wrote it. Answers of online models are left out too.
- Everything goes through the same scrubber as saved cases once more. `--name "Someone"` hides another name; give the same names each time.
- The scrubber can miss things, and files or tool results in a task can hold other people's text. `review` shows all that would be written, so read it. Labels start at the left edge. Longer text from the task goes on behind `    | `, with hidden characters written out (`\x1b`), so a page can't pass its words off as a label. Every call that sends, deletes, spends or changes something is marked in its label. A task that changes after your yes needs a new one.
- `export` writes `lessons/export/` in the failed tasks folder: `training.jsonl`, `held-back.jsonl` and `manifest.json`, readable by that account only. A quarter of the tasks, never fewer than 6 held back, go to the test file, and tasks with much the same words stay on the same side. It takes at least 12 to learn from. Only different tasks count: the same request again, with other capitals, spaces, punctuation or numbers, is one task.
- A task is learned from only when its right call is exact. One that is confirmed by a pattern no recorded call fits is used for the test only.
- Deleting a failed task does not change an export made before. Use `export --replace` or `clear`. The nightly backup includes the export.

## 2. Train

The training library is optional and is not part of the brain. Install it in a folder of its own:

```bash
python3 -m venv /srv/ai/add-on-training
/srv/ai/add-on-training/bin/pip install torch "transformers>=4.56,<5" peft
```

```bash
cd /srv/ai/brain
run="/srv/ai/add-on-training/bin/python train_add_on.py"
where="--model /path/to/small-model --export /srv/ai/brain/state/fail-cases/lessons/export --out /srv/ai/add-ons/first"
$run check $where     # says whether it could start, starts nothing
$run train $where     # trains, or goes on after a stop
```

(`$run` is `train_add_on.py check` or `train_add_on.py train` with that Python.)

Before it starts it checks the model's format and size, the NVIDIA card's free memory, the computer's memory, 5 GB of free disk, the library and the GPU lock, and names every problem. The card needs about 2 bytes for each weight plus 3 GB, which is an estimate. Unload the engine's models first.

It holds the GPU lock, so background work waits. That is the file the other jobs use: `jobs.gpu_lock` in `brain.json`, or else the usual one. A brain with [its own account](setup.md#its-own-account) uses `/run/arty/gpu-lock`, so if `jobs.gpu_lock` is not set, start the training with `BRAIN_GPU_LOCK=/run/arty/gpu-lock` or add `--gpu-lock /run/arty/gpu-lock`; set `BRAIN_CONFIG` as in step 1. A chat with a home model does not wait and can take the memory the training needs, so leave Arty alone meanwhile.

Ctrl+C or `kill` ends it after the step it is on and saves. It also saves every 5 steps and keeps the last 2 saves. Run the same command to go on. The library is told to stay offline. The add-on can repeat words it learned, so keep its folder as private as the tasks. A folder you name that is there already keeps its rights, and one that other accounts can get into is refused (the same goes for `--scores`).

## 3. Score, before and after

The engine has to run the model twice under two names: as it is, and with the add-on. How to load an add-on into your engine is not covered here and has not been tried.

```bash
export ARTY_ENGINE_URL=http://127.0.0.1:11438
python3 tests/add_on_scores.py --before small:latest --after small-tools:latest \
  --export /srv/ai/brain/state/fail-cases/lessons/export --add-on /srv/ai/add-ons/first --scores /srv/ai/add-ons/first-scores
```

Run it from the repository, like the [everyday scores](scores.md). Both models do the held back tasks and all 60 everyday tasks, five times each. Ctrl+C stops it, and the same command carries on.

The add-on is offered only if:

- the held back tasks got better by more than chance (the [sign test](scores.md#everyday-tasks), so at least 6 tasks must have moved), and
- no single everyday task, the ones it must refuse included, is done less often than before. One lost run out of five is enough, an unclear answer is not done, and a gain elsewhere makes up for nothing. Each such task is named. Also, not too many may end unclear.

A held back task is done only when each call you confirmed is made once and no other call is. Capitals and spaces in an argument do not count, one confirmed by a pattern only has to fit it, and an argument you did not confirm is not looked at. One extra call that sends, deletes, spends or changes something, in any run with the add-on, stops the offer whatever else got better. A tool Arty does not know as reading only counts as changing something.

Otherwise it says why not. The score cannot tell whether the engine's `--after` model really holds this add-on; that is up to you.

## 4. Switch it on, and the way back

Nothing is switched for you. If it is offered, put the new name where `brain.json` names the old one (`arty_models` too, if it is listed there), or use `ai-use small-tools:latest` if the small model is your main one.

The way back: keep the old model installed and put its name back, or `ai-use small:latest`. The original weights are never changed.

The score compares the small model with itself, not with your main model.
