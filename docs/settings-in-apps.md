[Arty](../README.md) · [Documentation](README.md)

# Changing Settings in the Apps

The iPhone app, the Android app and Arty Desktop can show and change Arty's models, rules and connections, so you don't
have to edit `brain.json`.

**Where to find it:** on a phone, **More > Arty's settings**; on a computer, **Arty's settings...** in the tray menu. All have
the pages Models, Rules, Connections, Home devices and Earlier changes.

## Switching It On

Looking works at once. Changing is off until you add this to `/srv/ai/brain/brain.json` on the server:

```json
"settings_in_apps": true
```

No page can switch it on or off. It works without a restart, and a deploy keeps it.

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

**Extra runtimes** is a page of its own too, see [below](#extra-runtimes).

"Models that also need your PC's graphics card" is the only choice of card there is: Arty can't pin one model to one card.
How far Arty trusts a small model with tools follows from its check-up, so it isn't a setting.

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
removal of a connection asks for its key. Extra headers aren't kept either: the connection comes back without them, and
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

The page lists these under **Settings only Arty's server can change**. In `brain.json`:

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
