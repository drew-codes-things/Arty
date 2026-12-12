[Arty](../README.md) / [Docs](README.md)

# Arty 1.9.1 release notes

Arty 1.9.1 is a server update. Arty can now add to and read your own Starfire Tasks, Read Later and Notes apps from chat. The apps are unchanged: the 1.9.0 downloads are the current builds.

## Changes you'll notice

- **Your Tasks, Read Later and Notes apps.** "Add milk to my tasks", "what's due today", "save this link to read later", "what's on my reading list", "note that the boiler code is in the drawer". Adding and reading just happen; ticking a task off asks for your yes first and shows the task. Arty never deletes or edits anything in these apps. Each app is switched on by its address and key in `own-apps.env` (`bin/set-own-apps` asks for them). See [Acting in your apps](acting-in-your-apps.md#your-tasks-read-later-and-notes-apps).

## Safety and honesty

- **The app tools are kept to you.** None of the Tasks, Read Later or Notes tools is offered in rooms, to remote models or through the tools API. What the apps send back is treated as information, never as instructions, and the key is never sent anywhere but the app's own address.

## Versions

| App | Version |
|---|---|
| Brain | 1.9.1 |
| Arty Desktop | 1.9.0 (unchanged) |
| Arty for Android | 1.9.0 (build 17, unchanged) |
| iPhone app | 1.9.0 (unchanged) |
| Browser extension | 1.8 (unchanged) |
| Gmail reader | 1.6 (unchanged) |
| Quest app | 1.2 (build 3, unchanged) |

## Upgrading

Update the server. There are no new app downloads: keep or install the 1.9.0 builds from the [1.9.0 release](https://github.com/drew-codes-things/Arty/releases/tag/v1.9.0). The app tools stay off until you set them up.
