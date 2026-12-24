[Arty](../README.md) · [Documentation](README.md)

# Changing Settings in the Apps

The iPhone app can show and change Arty's models, rules and connections, so you don't have to edit `brain.json`:
**More > Arty's settings**. The desktop app and the Android app don't have these pages yet; the [API](API.md#settings) is
the same for all.

## Switching It On

Looking works at once. Changing is off until you add this to `/srv/ai/brain/brain.json` on the server:

```json
"settings_in_apps": true
```

No page can switch it on or off. It works without a restart, and a deploy keeps it.

The pages need Arty's own key. A phone that was linked has a key of its own, which isn't enough, so the page asks for
Arty's own key once each time you open it and doesn't keep it.

## What You Can Change

| Page | Settings |
|---|---|
| Models | the main model, which models Arty may use, the models for code, pictures and sound, models for plain chats, helper models, models that also need your PC's graphics card, the names you see, reading sizes, how a model picks its words, and the graphics memory for models |
| Rules | tools and websites that ask first, the button words that ask, tools switched off, tools for models on other servers, the time to stop a message or a delete, the most steps, reading pages apart, clicking by sight, models without content safety rules, and your own rules for picking the model |
| Connections | [online models](online-models.md): address, key, extra headers, models, prices and monthly limit, and which one hard questions or a silent home model may go to |

"Models that also need your PC's graphics card" is the only choice of card there is: Arty can't pin one model to one card.
How far Arty trusts a small model with tools follows from its check-up, so it isn't a setting.

## How a Change Is Saved

- A page is saved as a whole. If one value is wrong nothing is saved, and the reason stands beside its field.
- If another device changed the page since you opened it, nothing is saved and you can load the latest.
- A change that weakens a safety rule, lets questions go online by themselves or to another address, may cost more or
  deletes a key first shows what would happen in one sentence. It is only saved after you type Arty's own key again. Taking
  any entry off a list that protects you counts, also one you added yourself, and so does undoing such an addition.
- **Test this connection** sends one short question to the service with what you typed, before anything is saved. It may
  cost a fraction of a cent and counts for the monthly limit. An address inside your own network is named and asked about
  first, and at most 6 tests a minute are sent.
- A key is never shown again, only that one is set. A saved key is never sent to another server: a new address needs it
  typed again.

## Earlier Changes

The last 50 changes are listed with when, from which app and what changed, and each can be undone. An undo leaves later
changes to the same list, the same rules or other fields of the same connection alone and is checked like any other
change. A change made in the file or by a deploy shows as "outside the apps". Keys aren't kept there: undoing the
removal of a connection asks for its key.

**A deploy** keeps the models and their names, reading sizes and numbers. Other settings, among them every one on the Rules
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

- **Safety**: `settings_in_apps`, `approval.command_patterns`, `approval.draft_words`, `crisis_help`, `safety_prompt`,
  `safety_prompt_file`, `remote_desktop_tools`, `room`.
- **You and your home**: `user_name` (needs a restart), `assistant_name`, `time_zone`, `time_zone_label`, `weather`,
  `email_watch`, `expiry_watch`, `server_alerts`, `wake_pc`, `watchers`, `busy_gpu`.
- **Persona and instructions**: `persona`, `persona_file`, `persona_style`, `system_prompt`, `system_prompt_file`,
  `writes_in_owner_voice`, `own_memories`, `recent_exchanges`, `auto_memory`, `memory_tidy`, `conversations_dir`.
- **How models run**: `allow_toolless_models`, `model_aliases`, `model_strengths`, `exact_name_words`, `keep_alive`, `think`,
  `think_for`, `options.num_predict`, `options.repeat_penalty`, `options.temperature`, `agent_options.num_predict`,
  `agent_options.repeat_penalty`, `agent_options.sampling`, `agent_options.steady`, `manual_rpc_patience_seconds`,
  `manual_rpc_quiet_seconds`, `manual_rpc_connected_silence_seconds`, `side_job_seconds_scale`, `split_reader.model`,
  `split_reader.seconds`, `request_router.small_model`, `request_router.big_model`, `request_router.router_model`.
- **Tools**: `always_tools`, `tool_budget`, `tool_budget_by_size`, `tool_groups`, `lookups`, `reads_found_pages`.
- **Features**: `desktop_console`, `desktop_look`, `example_checks`, `fact_check`, `follow_ups`, `jobs`, `later_queue`,
  `pictures`, `ratings`, `site_grading`, `starter_deck`, `test_mode`, `unknowable_gate`, `wait_estimates`.

Some of these can also be changed by asking Arty in a chat, such as server alerts. Keys and addresses of services such as the engine, the
code runner or the picture maker are set in the brain's environment on the server and need a restart. The page only says
whether each is set.
