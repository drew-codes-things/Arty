[Arty](../README.md) · [Documentation](README.md)

# Changing Settings in the Apps

The iPhone app, the Android app and Arty Desktop can show and change Arty's models, rules and connections, so you don't
have to edit `brain.json`.

**Where to find it:** on a phone, **More > Arty's settings**; on a computer, **Arty's settings...** in the tray menu. All have
the pages Models, Rules, Connections, Home devices and Earlier changes.

## Switching It On

Looking works at once. Changing is off until you allow it on Arty's own machine:

- **While setting Arty up** (one command or Docker): the last [setup page](easy-install.md#the-setup-pages) asks. "Keep it off" is chosen
  until you pick "Allow it".
- **Later**, with one command in a terminal on Arty's own machine:

| Your Arty | See how it stands | Allow it | Switch it off |
|---|---|---|---|
| Linux | `sudo arty-install apps` | `sudo arty-install apps on` | `sudo arty-install apps off` |
| macOS | `sudo /Library/Arty/arty-install apps` | `sudo /Library/Arty/arty-install apps on` | `sudo /Library/Arty/arty-install apps off` |
| Windows, as administrator | `cmd /c "C:\Program Files\Arty\arty-install.cmd" apps` | the same with `apps on` | the same with `apps off` |
| Docker, in the `install` folder | `docker compose exec arty python3 brain/setup_code.py apps` | the same with `apps on` | the same with `apps off` |
| The full home setup, on the server | `ai-app-settings` | `ai-app-settings on` | `ai-app-settings off` |

Allowing it says what that means and waits until you type `allow it`. Without somebody at a terminal it changes nothing, also with `--yes`. It works
without a restart, an update never changes your choice, and a deploy keeps it. After writing, the command reads the file again and says what it found.
Only one program changes the settings file at a time, so a save from an app can't undo what you said here. If another one is busy with it for
10 seconds, the command says so and changes nothing.

No app, web page or chat has a button or a setting for it: the setup pages answer only on the machine itself, need the one-time code and close when
you finish, and the command isn't on the network. The first screen of Arty Desktop can't do it either, because it only knows the address and the key
of an Arty that runs already. Arty's own tools that run commands ask for your yes each time before a command that runs this switch, writes Arty's
settings file, opens the setup pages again or shows Arty's own key, also inside `sh -c`, `docker exec` or
`docker compose exec`, and whatever your own rules say.
Arty goes by the words of a command: the same words in a commit message, a search or a listing don't ask, and where
Arty can't tell what a command does with them, it asks. A script file that is run is read first where Arty can open it, but not the scripts that one
starts. The question says which command it is and why Arty asks.

This rule is a help against mistakes and pushy pages, not a wall. Whoever may run commands as the user that owns the settings file can change that
file, and a script on another machine or a program that hides what it does isn't recognised. So read what Arty wants to run on the machine Arty
itself lives on. For a wall, let Arty run commands there as another user than the one that owns the file.

The pages need Arty's own key. A phone that was linked has a key of its own, which isn't enough, so the page asks for
Arty's own key once each time you open it and doesn't keep it. The Android app also drops the key and everything not saved
yet when Arty leaves the front, the screen locks or nothing is touched for two minutes, and says so on the page.

## What You Can Change

| Page | Settings |
|---|---|
| Models | the main model, which models Arty may use, the models for code, pictures and sound, models for plain chats, helper models, models that also need your PC's graphics card, the names you see, reading sizes, how a model picks its words, and the graphics memory for models |
| Rules | tools and websites that ask first, the button words that ask, tools switched off, tools for models on other servers, the time to stop a message or a delete, the most steps, reading pages apart, clicking by sight, models without content safety rules, and your own rules for picking the model |
| Connections | [online models](online-models.md): address, key, extra headers, models, prices and monthly limit, and which one hard questions or a silent home model may go to |
| Home devices | which devices of [Home Assistant](acting-in-your-apps.md#home-assistant) Arty may use, and which of those that can do harm it may change after your yes |

**Trusted online models** is a page of its own there: one switch for each online model you added. Switching one on shows, in
the server's own words, who gets what, and needs Arty's own key typed again. Switching it off is one tap. It works
without `settings_in_apps`. What the trust means: [Trusting a model](online-models.md#trusting-a-model).

**Download and remove models** is a page of its own in the Android app, on the iPhone and in Arty Desktop, see [below](#download-and-remove-models).
It needs a brain that has `/v1/engine/models`; with an older one it says so.

**Extra runtimes** is a page of its own too, see [below](#extra-runtimes).

"Models that also need your PC's graphics card" is about your PC. Which card of the engine's machine a model uses is chosen under
**Download and remove models**, see [more than one graphics card](#more-than-one-graphics-card).
How far Arty trusts a small model with tools follows from its check-up, so it isn't a setting.

## Download and Remove Models

**More > Arty's settings > Download and remove models** lists what is on your engine's disk: the size, whether it fits the graphics memory
set for models, and what Arty uses it for. Looking always works. Downloading and removing need the switch above and Arty's own key: a linked
phone's own key, a guest or the room for other people can't do it, and Arty has no tool for this page.

- **Download** offers every chat model the engine knows and says fits this machine, best first, with its size and whether it fits wholly or partly.
  Those the engine left out are listed with its reason, without a button. So is one whose size it can't tell. No other name or address can be
  typed in. It asks first, then shows the progress, and you can cancel. One download runs at a time.
- **A download that breaks off**, also because Arty was restarted, is told on the page. Download it again to go on where it stopped.
- **Remove** asks with the name and the size. A model in use can't be removed: one that has a job under Models, in your rules or in another setting that names it, one that is
  loaded right now, and the one that notices when someone may be in danger. If Arty can't find out which model a job's name stands for, it removes
  nothing. The question names the lists the model is still on, such as "Models Arty may use". The engine removes only models it downloaded itself.
- **Room on the disk:** where Arty runs on the engine's machine and can see its disk, the page says how much is free, and a download that wouldn't leave
  1 GB free doesn't start. The size before the start is mostly the engine's estimate from the model's name, so Arty looks again at the real size once the
  download begins and ends it if that is too large. After a download that broke off, only the rest has to fit, and Arty learns how much that is
  when it goes on. The engine doesn't tell its free disk, so where Arty can't see it the page and the question say so.

An engine that only lists its models can't download or remove them here.

### More Than One Graphics Card

If the engine's machine has more than one card, the page shows each with its memory, how much is free and its id. Each model says which card it is set
to use, or how it is split over them, and what the engine suggests. "Chosen automatically" means that the engine's runtime picks.

On the iPhone, in the Android app and in Arty Desktop you can choose the card there too. Each model then also says who set its card (an app, the engine's own file or nobody) and whether it
fits there when nothing else is loaded. Choosing needs the same switch and key as removing a model, and asks first:

- **Automatic** leaves it to the engine's runtime, **Card 1**, **Card 2** and so on put the model on that card, and **The engine's own file** takes back
  a choice made in an app, also one the engine doesn't use. The question says when the model is too big for the card.
- A choice in an app counts over the engine's own file, from the next time the model is loaded. The file itself isn't changed.
- A split over several cards is only shown.
- Each change stands under [Earlier changes](#earlier-changes) and can be undone there, also when only one card is left.
- A change counts only once the engine shows it. If Arty can't see whether it was made, the page says so and nothing is noted under Earlier changes.
- If the engine refuses, such as for a card that is gone, the page shows its reason and nothing changes. The engine takes a choice only from its own
  machine, so Arty has to run there.

With one card or none there is no card to choose. Without any card the page says so. If a model still has a choice made in an app, such as for a card that
was taken out of the machine, the page says that the card isn't there now, and **Automatic** and **The engine's own file** can still be chosen.

An older engine takes no choice from an app. The page says so and shows the cards. If the engine says that it can't give out its cards, such as with Vulkan, the page shows its reason and the way below doesn't work either. Otherwise you set it on the engine's machine:

1. Put `gpu` under the model's name in `model_settings` in the engine's `engine.json`, with the id of the card from the page:

   ```json
   "model_settings": {"example-model:8b": {"gpu": "GPU-11111111-aaaa-bbbb-cccc-222222222222"}}
   ```

   `python3 -m arty_engine gpu-layout` there prints these lines for the engine's whole suggestion, also for a split, and the `vram_budget_mb` that goes with it.
2. Restart the engine.

To go back to automatic, take `gpu` out again, or set it to `"auto"`, and restart the engine.

## Extra Runtimes

A runtime is the program that runs a model. Your engine has a normal one, and may offer others made by other projects, for one
kind of graphics card or for very big models. Every model stays on the normal one until you choose otherwise.

**More > Arty's settings > Extra runtimes** lists them. Each line of what a runtime needs says **Met**, **Not met** or **Not
sure**, beside what this machine has. A runtime can only be picked when every line is met. Otherwise it is greyed out, with the
engine's reason. **Check again** makes the engine read the machine again, such as after a new graphics card. The page also says
what the maker doesn't state, which models use a runtime, and why the engine put a model back on the normal one.

- **Install** first asks with the size and the licence the engine gives. Nothing is downloaded before you say yes.
- **Use for this model** moves the model you picked at the top to an installed runtime, from its next start.
- **Back to the normal runtime** undoes that.

Installing and using are off until `"extra_runtimes": true` is in the engine's own `engine.json` and the engine was restarted.
The page says so while it is off. An engine that doesn't know extra runtimes says so on the page, and nothing changes for you.

**Not everything on the list is ready.** A runtime whose download the engine can't check yet is greyed out and says **Not ready
yet**, with the engine's reason. Another one is only listed because it is set up by hand. Most of those you installed
yourself can be used once their path is in `engine.json`.

## How a Change Is Saved

- A page is saved as a whole. If one value is wrong nothing is saved, and the reason stands beside its field.
- If another device changed the page since you opened it, nothing is saved and you can load the latest.
- A change that weakens a safety rule, lets questions go online by themselves or to another address, may cost more or
  deletes a key first shows what would happen in one sentence. It is only saved after you type Arty's own key again. Taking
  any entry off a list that protects you counts, also one you added yourself, and so does undoing such an addition.
- Another key or other extra headers for a connection you already have ask too, as your questions could then reach another
  account. Adding a new connection doesn't ask, as nothing goes to it until you pick it.
- A new model with a price of 0 in a connection with a monthly limit asks, because the limit can't stop what it spends.
- Your rules for picking the model ask when they could send chats to a small or big model without content safety rules.
- **Test this connection** sends one short question to the service with what you typed, before anything is saved. It may
  cost a fraction of a cent and counts for the monthly limit. An address inside your own network is named and asked about
  first, and at most 6 tests a minute are sent.
- A key is never shown again, only that one is set. A saved key is never sent to another server: a new address needs it
  typed again.

## Earlier Changes

The last 50 changes are listed with when, from which app and what changed, and each can be undone. An undo leaves later
changes to the same list, the same rules or other fields of the same connection alone and is checked like any other
change. A change made in the file or by a deploy shows as "outside the apps". Keys aren't kept there: undoing the
removal of a connection asks for its key. The [graphics card of a model](#more-than-one-graphics-card) is listed here too. Extra headers aren't kept either: the connection comes back without them, and
Arty names the ones you have to type again under Connections.

**A deploy** keeps the models and their names, reading sizes and numbers, and the devices you ticked. Other settings, among them every one on the Rules
page that the repository's `brain.json` also has, go back to the value in the repository, as they did before. The deploy
prints them and they show under Earlier changes, where you can undo it. Put a change you want to keep for good in the
repository's `brain/brain.json` too.

## What No Page Can Switch Off

- The help Arty gives when someone may be in danger, and its checks about self-harm and children, for every model.
- Arty's safety instructions and the settings of its room for other people.
- Asking first for the tools, button words and commands on Arty's own list. You can add to it, not take from it.
- At least 5 seconds to stop a message or a delete.
- The short list of tools a model on someone else's server can have, and what may leave your home.

## What Only the File Can Change

The page lists these under **Settings only Arty's server can change**. In `brain.json`, where `settings_in_apps` also has
[a command](#switching-it-on):

- **Safety**: `settings_in_apps`, `approval.command_patterns`, `crisis_help`, `safety_prompt`,
  `safety_prompt_file`, `remote_desktop_tools`, `room`.
- **You and your home**: `user_name` (needs a restart), `assistant_name`, `time_zone`, `time_zone_label`, `weather`,
  `email_watch`, `expiry_watch`, `server_alerts`, `wake_pc`, `watchers`, `busy_gpu`.
- **Persona and instructions**: `persona`, `persona_file`, `persona_style`, `system_prompt`, `system_prompt_file`,
  `writes_in_owner_voice`, `own_memories`, `recent_exchanges`, `auto_memory`, `memory_tidy`, `conversations_dir`.
- **How models run**: `allow_toolless_models`, `check_up_after_update`, `model_aliases`, `model_strengths`, `exact_name_words`, `keep_alive`, `think`,
  `think_for`, `options.num_predict`, `options.repeat_penalty`, `options.temperature`, `agent_options.num_predict`,
  `agent_options.repeat_penalty`, `agent_options.sampling`, `agent_options.steady`, `manual_rpc_patience_seconds`,
  `manual_rpc_quiet_seconds`, `manual_rpc_connected_silence_seconds`, `side_job_seconds_scale`, `split_reader.model`,
  `split_reader.seconds`, `mark_fixed_prompt`, `request_router.small_model`, `request_router.big_model`, `request_router.router_model`.
- **Tools**: `always_tools`, `tool_budget`, `tool_budget_by_size`, `tool_groups`, `lookups`, `reads_found_pages`.
- **Features**: `desktop_console`, `desktop_look`, `example_checks`, `fact_check`, `follow_ups`, `jobs`, `later_queue`,
  `learn_from_failures`, `live_camera`, `pc_takeover`, `pictures`, `ratings`, `site_grading`, `starter_deck`, `test_mode`, `understanding_pass`, `unknowable_gate`, `wait_estimates`.

Some of these can also be changed by asking Arty in a chat, such as server alerts. Keys and addresses of services such as the engine, the
code runner or the picture maker are set in the brain's environment on the server and need a restart. The page only says
whether each is set.
