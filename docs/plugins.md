[Arty](../README.md) / [Docs](README.md)

# Plugins

A plugin adds tools and skills somebody else made. Plugins are off until you switch them on, and they install only from a file: one on your phone, or one on the computer Arty runs on. Nothing is downloaded.

**Where to find it:** on the iPhone, **More > Plugins**: what is installed, what each plugin may do, where it came from, a switch for all of them and
one for each. Arty Desktop and the Android app don't have this page yet; there you see the Allow card and the plugin's tools at work in a chat, and
the rest goes through the [API](API.md#plugins).

## Installing One

1. On the iPhone open **More > Plugins**. It needs Arty's own key: a phone that was linked has a key of its own, so the page asks for Arty's own key each
   time you open it and doesn't keep it.
2. Switch on **Use plugins**.
3. Choose the plugin's `.zip` on your phone and tap **Show what it may do**. For one on the computer Arty runs on, put its folder or `.zip` in the plugin
   folder (`plugins` next to `arty.db`, or wherever `PLUGIN_FOLDER` points), open **It is on the computer Arty runs on** and type its name.
4. Read the card, then tap **Allow** or **Deny**. It shows up in every app. It starts, in Arty's words, with one line for each thing the plugin may do. Web addresses or folders that are too long for their line are only counted there and listed in full right below. Then comes what the plugin says about itself, its tools and its skills. Nothing is installed until you allow it. A card too long for Discord or Telegram shows only the first part there and can be allowed only in the apps. The page has no **Allow** on a card that didn't arrive whole.

What gets installed is the copy Arty read when it made the card, so swapping the file afterwards changes nothing.

An update is a newer version of the same name. It always shows a new card, which names what it asks for that the old one did not have. Until you say yes, the old version keeps running with its old permissions.

The switch on a plugin's card rests that one plugin: its tools and skills aren't offered and don't run until you switch it on again. A call that is running then ends at once: nothing more is fetched for it, its result is thrown away and Arty says the plugin was switched off. **Use plugins** and **Remove** do the same. An update leaves the switch as it is.

**Remove** asks first, and then takes away its tools, its code, its permissions, its skills and any card still open. The finished task that installed it stays in your task list.

### With curl

The same through the [routes](API.md#plugins), with Arty's own key. On the brain's container, as root:

```bash
. /srv/ai/secrets/brain.env
ask() { curl -s -X "$1" "http://127.0.0.1:8081/v1/plugins$2" -H "Authorization: Bearer $BRAIN_API_KEY" -H "Content-Type: application/json" ${3:+-d "$3"}; }
ask PUT "" '{"on": true}'
ask POST "" '{"file": "dice.zip"}'
ask GET ""
ask PUT /dice-roller '{"on": false}'
ask DELETE /dice-roller
```

`POST` takes a name in the plugin folder and raises the card, which you answer in any app.

## What a Plugin May Do

| Permission | What it means |
|---|---|
| `"network": ["api.example.org"]` | read these web addresses over https, exactly these hosts and nothing under or beside them; at most 10 |
| `"files": ["~/Notes"]` | read files in these folders on the PC, never change them. A link that leads out of them is refused, and so are a file with a second name (a hard link) and a folder that is itself a link to somewhere else. Not the whole home folder, and never hidden files, keys or passwords |
| `"pc_control": true` | ask for `open_app`, `type_text`, `press_keys`, `click` or `write_file`. The plugin never does it itself: Arty has to, and each one asks you first |
| `"memory_read": true` | search what Arty remembers about you |

Leave a permission out and the plugin does not have it. The code of a tool runs in the [code runner](repository-layout.md), a sandbox with no network, no home folder and no keys, so without the code runner plugin tools do not run at all. Its tools are offered only in your own chats: not in background jobs, rooms or shared groups, and not to online models unless `remote_tools` names them.

A plugin without `memory_read` is also never handed what Arty knows: every word and number in its inputs has to come from your newest message or from what the same plugin answered since then. If anything else is in them, you get a card with the exact inputs and nothing is sent until you say yes. In a background job the call is refused instead; if a plugin call was approved on a job's card all the same, it doesn't run and Arty tells you to ask for it in your own chat. A few things need no card, because your message already says them another way:

- `true`, `false`, 0, 1 and small joining words such as "from" and "to"
- a number written as a word ("twenty five" for 25) or without zeros at its end (45.5 for 45.50), a plural, and the usual names and signs of a unit or currency ("miles" and "mi", "$" and "usd")
- a number your words stand for: 6 for a dice, 2 for a coin, a pair, a couple or twice, 12 for a dozen, 7 for a week, 60 for an hour or a minute, 120 for two hours in minutes, 100 for percent, 09:00 for 9am and 17:00 for 5pm
- a sum in signs: 12*7 for "12 times 7" and 2+3 for "2 plus 3"
- the date of today, tomorrow, yesterday or a weekday you name

Marks and digits can spell something out, so more than one of them in a row (such as "... --- ..." or "0 1 1 0") needs a card unless your message holds the same row. One number from the list above is fine, and so is one mark next to a word. An input that is only spaces, and line breaks or double spaces your message does not have, need a card too.

"Again", "one more" or a "yes" to an offer never opens an earlier message: the card comes with the exact inputs, even when they are the same as last time. Every card names the plugin and ends with a fingerprint of the plugin's files, the tool and the inputs. A yes allows that one call, once: a tool of the same name in another plugin asks again, also one added after the card, and so does a plugin that was changed since. A plugin that changes between the check of a call and its run is not run.

What this does not stop: a plugin with both a web address and your files or memory can send what it reads there. The card says so. The check on inputs compares words, so it can't see a fact the model has put in a code made of words you used, the small joining words or what the plugin answered. The content hash shows that a plugin was not changed or damaged, not who made it.

## Writing One

A plugin is a flat folder, or a `.zip` of its files without a folder around them: `plugin.json`, one or more `.py` files and, if you like, `README.md` and `LICENSE`. At most 20 files, 100,000 bytes each and 500,000 together. The `about` texts of a tool and its inputs are at most 500 characters together, and all of them at most 1,000, so that they fit on the card.

```json
{
  "format": 1,
  "name": "dice-roller",
  "version": "1.0.0",
  "about": "Rolls dice for games.",
  "permissions": {"network": ["api.example.org"]},
  "tools": [{"name": "roll", "about": "Rolls one die.", "file": "roll.py",
             "inputs": {"sides": {"type": "integer", "about": "how many sides", "needed": true}}}],
  "skills": [],
  "content_hash": "sha256:..."
}
```

Every field is needed, and a field Arty does not know is refused. Input types are `string`, `integer`, `number` and `boolean`.

A tool is a Python program that uses only the standard library. It reads one JSON object from standard input and prints one:

```python
import json, sys

given = json.load(sys.stdin)
if not given["answers"]:
    print(json.dumps({"ask": {"url": "https://api.example.org/roll"}}))
else:
    print(json.dumps({"result": given["answers"][0].get("text", "no answer")}))
```

- `given` holds `tool`, `arguments` and `answers`. To get something, print `{"ask": {"url": "..."}}`, `{"ask": {"file": "~/Notes/list.txt"}}` or `{"ask": {"memory": "..."}}`. The program is then run again from the start with the answer added: `{"text": "..."}`, with a `status` for a page, or `{"error": "..."}`. At most 5 asks, and each answer is cut at 3,000 characters.
- To finish, print `{"result": "..."}`, at most 4,000 characters in all. With `pc_control` it may add `"pc": {"action": "open_app", "arguments": {...}}`.
- Asking for something the plugin was not allowed stops the tool.

A skill has a `name`, `topics` and `steps` in the shape `GET /v1/skills` shows (`tool`, `inputs`, `fixed`, `again`), and may only use the steps Arty has a check for. It holds no text of its own. It is suggested only when that check passes, and is set aside when it stops passing.

The content hash covers everything: write the manifest without `content_hash` as JSON with sorted keys and no spaces (`json.dumps(manifest, sort_keys=True, separators=(",", ":"))`), take the SHA-256 of that text and of each other file, make one line per file (`<hash>  <name>`, sorted by name, the manifest as `plugin.json`), and take the SHA-256 of those lines. `plugin_package.content_hash` in `brain/` does it.
