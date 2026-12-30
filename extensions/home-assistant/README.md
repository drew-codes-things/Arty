[Arty](../../README.md) / Arty for Home Assistant

# Arty for Home Assistant

A small custom component that adds Arty to Home Assistant as a conversation agent, so a Home Assistant voice device can
ask Arty things. It is off until you make a key for it and add it.

The other direction, Arty reading and changing devices in your home, needs no component: see
[Home Assistant in Acting for You](../../docs/acting-in-your-apps.md#home-assistant).

## What It Can and Can't Do

- It sends the words Home Assistant heard, and up to 11 earlier messages of the same conversation, to
  `POST /v1/home-voice/chat` on Arty, and hands the answer back to be spoken. Nothing else is sent: no device list, no
  names, no states.
- Its key can only chat. Arty has no tools, memories, files or devices in this chat, so nobody in the room can hear
  your private things or open a door by talking to it. It says so when asked.
- Arty keeps nothing of these conversations. Home Assistant may keep its own history.
- A key gets 10 answers a minute and 120 an hour, and Arty writes one voice answer at a time.
- When Arty can't be reached, is busy or refuses the key, the voice device says that.

To switch devices by voice, turn on **Prefer handling commands locally** for the assistant in Home Assistant: it then
handles "turn on the lamp" itself, and Arty answers the rest.

## Setup

1. Make a key. On the iPhone open **More > Home Assistant**, tap **Make a key**, then **Copy the key**. It starts with `arty_home_` and is shown only
   this once. When the page asks, type Arty's own key: the key of a linked phone can't make other keys. No iPhone? See [With curl](#with-curl).
2. Copy the folder `custom_components/arty` into the `custom_components` folder next to Home Assistant's
   `configuration.yaml` (make that folder if it isn't there), and restart Home Assistant.
3. In Home Assistant open **Settings > Devices & services > Add integration**, choose **Arty**, and give Arty's address
   (`http://<AI_ADDRESS>:8081`) and the key. The key is checked before it is saved.
4. Under **Settings > Voice assistants**, choose **Arty** as the conversation agent of the assistant your voice device uses.

Over plain `http` the key and the words cross your home network unprotected, so the component accepts `http` only for an
address on your own network and `https` for anything else. It never follows a redirect. Home Assistant keeps the key in
its own settings storage.

The same page shows when each key was last used. To stop it, delete the integration in Home Assistant and tap **Take back** on the key; it stops
working at once. For a new key, delete the integration and add it again.

### With curl

On the brain's container, as root:

```bash
. /srv/ai/secrets/brain.env
curl -s -X POST http://127.0.0.1:8081/v1/devices -H "Authorization: Bearer $BRAIN_API_KEY" \
  -H "Content-Type: application/json" -d '{"name": "Home Assistant", "kind": "home_voice"}'
```

The answer holds `api_key`, shown only this once. `GET /v1/devices` lists the keys with `last_used`, and `DELETE /v1/devices/{id}` turns one off.

## Tests

`python -m pytest tests/test_home_assistant_component.py` from the repository's folder runs the component against
stand-ins for Home Assistant. It has not been run inside a real Home Assistant or with a real voice device yet. It follows
Home Assistant's current developer documentation, so use a recent release.
