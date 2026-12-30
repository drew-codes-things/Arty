import os
import re
import threading
from pathlib import Path

import allow_cards
import notify
import plugin_package
import plugin_permissions
import plugin_store
import skill_shape
import skill_store
import skill_use
import store

from plugin_permissions import PluginError
from steering import task_links

SOURCE = "plugins"
INSTALL_TOOL = "plugin_install"
FOLDER_SETTING = "PLUGIN_FOLDER"
FOLDER_NAME = "plugins"
PLACED_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
STILL_ASKED = frozenset({"waiting", "queued", "running"})
SHOWN_HASH_CHARS = 23
MOST_ORIGIN_CHARS = 100
PLACED = "{file} in the plugin folder"
SENT_ENDING = ", sent from an app"
SENT = "{file}" + SENT_ENDING
SENT_BY_THE_OWNER = "a file you sent"
MARKUP = re.compile(r"[\[\]<>*_~`|\\]+")
WEB_ADDRESS_MARK = re.compile(r":(?=//)")
NEEDS_MAIN_KEY = "only Arty's own key can see or change plugins"
BAD_REQUEST = ('send {"file": "..."}, the name of a folder or .zip archive in the plugin folder on the computer Arty runs on, or '
               '{"file": "...", "data": "..."} with a .zip archive as base64')
BAD_SWITCH = 'send {"on": true} or {"on": false}'
SWITCHED_OFF = "Plugins are switched off, so nothing was installed."
DENIED = "You said no, so nothing was installed."
NOT_ALLOWED = "Nobody allowed this plugin, so nothing was installed."
NOT_WAITING = "That plugin isn't waiting any more, so nothing was installed."
CHANGED_SINCE = "What is installed changed after that card was made, so nothing was installed. Ask again for a new card."
NOT_FOUND = 404, {"error": {"message": "no such plugin"}}
ASK_TO_INSTALL = 'Install the plugin "{name}" {version}?'
ASK_TO_UPDATE = 'Update the plugin "{name}" from {earlier} to {version}?'
IN_ITS_WORDS = "It says about itself: {about}"
MORE = "It asks for more than before:"
SAME = "It asks for nothing more than before."
ALLOWS = "If you allow it, it may:"
NEW_ADDRESSES, NEW_FOLDERS = "New web addresses:", "New folders:"
ALL_ADDRESSES, ALL_FOLDERS = "All web addresses:", "All folders:"
BLOCKED = "Everything else stays blocked, and its tools never see your keys."

changing = threading.RLock()


def refused(status: int, message: str) -> tuple[int, dict]:
    return status, {"error": {"message": message}}


def plugin_folder() -> Path:
    return Path(os.environ.get(FOLDER_SETTING) or Path(store.DB_FILE).parent / FOLDER_NAME)


def quoted(words: str) -> str:
    plain = WEB_ADDRESS_MARK.sub(": ", MARKUP.sub(" ", words)).replace('"', "'")
    return f'"{" ".join(plain.split())}"'


def input_line(name: str, given: dict) -> str:
    return f'  - It gets {name} ({given["type"]}): {quoted(given["about"])}'


def tool_lines(tool: dict) -> list[str]:
    return [f'- Tool {tool["name"]}: {quoted(tool["about"])}', *(input_line(name, given) for name, given in tool["inputs"].items())]


def skill_line(skill: dict) -> str:
    does = ", ".join(skill_shape.shown_step(step)["does"] for step in skill["steps"])
    return f'- Skill {quoted(skill["name"])}: {does}'


def bullets(lines: list[str]) -> list[str]:
    return [f"- {line}" for line in lines]


def permission_lines(permissions: dict) -> list[str]:
    asked = plugin_permissions.lines(permissions, plugin_permissions.named_or_counted)
    warning = plugin_permissions.warning(permissions)
    return [ALLOWS, *bullets(asked), *([warning] if warning else [])] if asked else [plugin_permissions.NOTHING]


def lines_about_the_change(more: dict | None) -> list[str]:
    if more is None:
        return []
    asked = plugin_permissions.lines(more, plugin_permissions.named_or_counted)
    return [MORE, *bullets(asked)] if asked else [SAME]


def lists_left_out(permissions: dict | None, addresses: str, folders: str) -> list[str]:
    if permissions is None:
        return []
    return [f"{heading} {plugin_permissions.named(permissions[kind])}"
            for kind, heading in ((plugin_permissions.NETWORK, addresses), (plugin_permissions.FILES, folders))
            if plugin_permissions.is_too_long_to_name(permissions[kind])]


def card_text(asked: dict, earlier: dict | None) -> str:
    manifest, permissions = asked["manifest"], asked["permissions"]
    question = ASK_TO_UPDATE.format(earlier=earlier["version"], **manifest) if earlier else ASK_TO_INSTALL.format(**manifest)
    more = plugin_permissions.more_than(permissions, earlier["permissions"]) if earlier else None
    own_words = [question, *lines_about_the_change(more), *permission_lines(permissions), BLOCKED,
                 f"Content hash: {manifest['content_hash'][:SHOWN_HASH_CHARS]}", *lists_left_out(more, NEW_ADDRESSES, NEW_FOLDERS),
                 *lists_left_out(permissions, ALL_ADDRESSES, ALL_FOLDERS)]
    its_words = [IN_ITS_WORDS.format(about=quoted(manifest["about"])), *(line for tool in manifest["tools"] for line in tool_lines(tool)),
                 *map(skill_line, manifest["skills"])]
    return "\n".join([*own_words, allow_cards.OUTSIDE_WORDS, *its_words])


def is_not_newer(version: str, earlier: dict | None) -> bool:
    return earlier is not None and plugin_package.version_key(version) <= plugin_package.version_key(earlier["version"])


def withdraw(asked: dict) -> None:
    if store.cancel_task(asked["task_id"], None):
        allow_cards.announce_task_withdrawn(asked["task_id"])
    plugin_store.drop_request(asked["task_id"])


def withdraw_requests(name: str) -> bool:
    asked = [request for request in plugin_store.requests() if request["name"] == name]
    for request in asked:
        withdraw(request)
    return bool(asked)


def waiting_requests() -> list[dict]:
    waiting = []
    for asked in plugin_store.requests():
        task = store.get_task(asked["task_id"])
        if task and task["status"] in STILL_ASKED:
            waiting.append(asked)
        else:
            plugin_store.drop_request(asked["task_id"])
    return waiting


def raise_card(package: plugin_package.Package, earlier: dict | None, origin: str) -> dict:
    asked = {"manifest": package.manifest, "permissions": package.permissions}
    text = card_text(asked, earlier)
    title = f"Plugin: {package.name} {package.version}"
    task = store.create_task(title, "Install the plugin you allow.", SOURCE)
    plugin_store.keep_request(task["id"], package.name, package.manifest, package.files, origin)
    call = {"name": INSTALL_TOOL, "arguments": {"name": package.name, "version": package.version, "content_hash": package.content_hash}}
    allow_cards.hold_task_on_card(task["id"], {"kind": "approval", "message": text, "call": call}, status="waiting")
    buttons = task_links(store.get_task(task["id"]), [("Allow", "approve"), ("Deny", "deny")])
    notify.send(f"{title} (task #{task['id']})", text, buttons, urgent=True, category=notify.APPROVALS)
    return {"task_id": task["id"], "name": package.name, "version": package.version, "card": text}


def one_line(name: str) -> str:
    return " ".join("".join(letter if letter.isprintable() else " " for letter in name).split())[:MOST_ORIGIN_CHARS]


def ask_to_install(body) -> tuple[int, dict]:
    file, data = (body.get("file"), body.get("data")) if isinstance(body, dict) else (None, None)
    is_sent = isinstance(data, str)
    if not isinstance(file, str) or not (is_sent or data is None and PLACED_NAME.fullmatch(file)):
        return refused(400, BAD_REQUEST)
    if not plugin_store.is_on():
        return refused(409, SWITCHED_OFF)
    try:
        package = plugin_package.read_sent(data) if is_sent else plugin_package.read(plugin_folder() / file)
    except PluginError as error:
        return refused(400, f"I can't install that plugin: {error}.")
    with changing:
        earlier = plugin_store.get(package.name)
        if is_not_newer(package.version, earlier):
            return refused(409, f"{package.name} {earlier['version']} is installed already, and this isn't newer.")
        withdraw_requests(package.name)
        return 202, raise_card(package, earlier, (SENT if is_sent else PLACED).format(file=one_line(file)))


def refusal_to_install(asked: dict | None, task_id: int, content_hash: str) -> str | None:
    card = store.newest_task_card(task_id)
    if card is None or card["state"] != allow_cards.ALLOWED:
        return NOT_ALLOWED
    if not plugin_store.is_on():
        return SWITCHED_OFF
    if asked is None or plugin_package.content_hash(asked["manifest"], asked["files"]) != content_hash:
        return NOT_WAITING
    earlier = plugin_store.get(asked["name"])
    if is_not_newer(asked["version"], earlier) or card_text(asked, earlier) != card["text"]:
        return CHANGED_SINCE
    return None


def add_skill(skill: dict, offered: dict) -> tuple[int | None, str]:
    try:
        added = skill_store.add(skill, outside=True)
    except skill_store.SkillError as error:
        return None, f'Its skill "{skill["name"]}" was left out: {error}'
    if reason := skill_use.recheck(added, offered):
        return added["id"], f'Its skill "{added["name"]}" won\'t be used for now: {reason}.'
    return added["id"], ""


def add_skills(asked: dict, offered: dict) -> list[str]:
    kept, notes = [], []
    for skill in asked["manifest"]["skills"]:
        added, note = add_skill(skill, offered)
        if added is not None:
            kept.append(added)
            plugin_store.note_skills(asked["name"], kept)
        notes += [note] if note else []
    return notes


def forget_skills(name: str, skills: list[int]) -> None:
    for skill in skills:
        skill_store.forget(skill)
    plugin_store.note_skills(name, [])


def install(task_id: int, content_hash: str) -> str:
    with changing:
        asked = plugin_store.request(task_id)
        if reason := refusal_to_install(asked, task_id, content_hash):
            plugin_store.drop_request(task_id)
            return reason
        earlier = plugin_store.get(asked["name"])
        old_skills = earlier["skills"] if earlier else []
        offered = skill_use.offered_now() if asked["manifest"]["skills"] else {}
        plugin_store.install(asked, old_skills)
        forget_skills(asked["name"], old_skills)
        return " ".join([f"{'Updated' if earlier else 'Installed'} the plugin {asked['name']} {asked['version']}.", *add_skills(asked, offered)])


def settle(task: dict, waiting: dict) -> None:
    if not waiting.get("decision"):
        return
    if waiting["decision"] == "approve":
        result = install(task["id"], waiting["call"]["arguments"]["content_hash"])
    else:
        plugin_store.drop_request(task["id"])
        result = DENIED
    store.update_task(task["id"], status="done", waiting=None, result=result)
    notify.send(f"Arty: {task['title']}", result, category=notify.OTHER)


def uninstall(name: str) -> tuple[int, dict]:
    with changing:
        withdrawn = withdraw_requests(name)
        plugin = plugin_store.get(name)
        if plugin is None:
            return (200, {"ok": True}) if withdrawn else NOT_FOUND
        forget_skills(name, plugin["skills"])
        plugin_store.remove(name)
        return 200, {"ok": True}


def shown_origin(origin: str) -> dict:
    if origin.endswith(SENT_ENDING):
        return {"from": SENT_BY_THE_OWNER, "file": origin.removesuffix(SENT_ENDING)}
    return {"from": origin, "file": ""}


def public(plugin: dict) -> dict:
    manifest = plugin["manifest"]
    kept = [skill for skill in skill_store.listed() if skill["id"] in plugin["skills"]]
    return {"name": plugin["name"], "version": plugin["version"], "about": manifest["about"], "permissions": plugin["permissions"],
            "may": plugin_permissions.lines(plugin["permissions"]) or [plugin_permissions.NOTHING],
            "tools": [{"name": plugin_store.tool_name(plugin["name"], tool["name"]), "about": tool["about"]} for tool in manifest["tools"]],
            "skills": [{field: skill[field] for field in ("id", "name", "state", "reason")} for skill in kept],
            "content_hash": manifest["content_hash"], "installed": plugin["installed"], "on": plugin["on"], **shown_origin(plugin["origin"])}


def shelf() -> dict:
    waiting = [{"task_id": asked["task_id"], "name": asked["name"], "version": asked["version"],
                "card": card_text(asked, plugin_store.get(asked["name"]))} for asked in waiting_requests()]
    return {"on": plugin_store.is_on(), "plugins": [public(plugin) for plugin in plugin_store.listed()], "waiting": waiting}


def is_a_switch(body) -> bool:
    return isinstance(body, dict) and isinstance(body.get("on"), bool)


def switched(body) -> tuple[int, dict]:
    if not is_a_switch(body):
        return refused(400, BAD_SWITCH)
    plugin_store.switch(body["on"])
    return 200, shelf()


def switched_one(name: str, body) -> tuple[int, dict]:
    if not is_a_switch(body):
        return refused(400, BAD_SWITCH)
    with changing:
        if plugin_store.get(name) is None:
            return NOT_FOUND
        plugin_store.switch_one(name, body["on"])
        return 200, public(plugin_store.get(name))


def answer(method: str, rest: list[str], body) -> tuple[int, object] | None:
    if not rest:
        return {"GET": lambda: (200, shelf()), "PUT": lambda: switched(body),
                "POST": lambda: ask_to_install(body)}.get(method, lambda: None)()
    if len(rest) != 1 or method not in ("GET", "PUT", "DELETE"):
        return None
    if method == "PUT":
        return switched_one(rest[0], body)
    if method == "DELETE":
        return uninstall(rest[0])
    plugin = plugin_store.get(rest[0])
    return (200, public(plugin)) if plugin else NOT_FOUND
