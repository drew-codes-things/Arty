import hashlib
import hmac
import json
import logging
from dataclasses import dataclass, field

import models
import online_models
import settings_catalogue as catalogue
import settings_file
import settings_versions

from environment import BRAIN_KEY
from settings_checks import Around, NotAllowed

log = logging.getLogger("brain")

MARK_CHARS = 24
ITEM_SEPARATOR = "/"
KEY_CHANGED = "new_key"
UNKNOWN_SETTING = "Arty has no setting with this name here."
MAIN_NOT_ALLOWED = "The main model has to be in the list of models Arty may use."
MAIN_IS_A_HELPER = "The main model can't be a helper model, as those never answer chats."
STILL_IN_USE = "{name} is still picked as {label}. Pick another one there first."
SEVERAL_ANSWERS = "This must be a set of named entries."
NEW_KEY_STAYS = "A key that was replaced isn't kept, so it can't be put back. Type it under Connections instead."
NOTHING_TO_UNDO = "This change is already undone, so there is nothing to put back."
NO_SUCH_VERSION = f"That change isn't kept any more: Arty keeps the last {settings_versions.KEPT_VERSIONS}."
CHANGED_ELSEWHERE = "These settings were changed somewhere else since you opened them, so nothing was saved. Look at them again."
HEADERS_STAY_GONE = "{name} comes back without its extra headers ({headers}), as their values aren't kept. Type them again under Connections."
HISTORY_NOT_WRITTEN = "Saved, but this change couldn't be added to the earlier changes, so it can't be undone from there."
PICKED_FROM_ALLOWED = ("coding_model", "vision_model", "audio_model")
EDITABLE_FAILURES = (settings_file.UnreadableSettingsFile, settings_versions.UnreadableVersions, online_models.UnreadableSettings)


class Refused(Exception):
    def __init__(self, problems: dict[str, str]):
        super().__init__(next(iter(problems.values())))
        self.problems = problems


class ChangedElsewhere(Exception):
    pass


class NoSuchVersion(LookupError):
    pass


class NeedsYes(Exception):
    def __init__(self, asks: list[dict]):
        super().__init__(asks[0]["sentence"])
        self.asks = asks


@dataclass
class Plan:
    before: dict
    after: dict
    private: dict
    new_keys: list[str] = field(default_factory=list)
    asks: list[dict] = field(default_factory=list)

    @property
    def changes(self) -> list[dict]:
        return changes_between(self.before, self.after) + [
            {"setting": "providers", "item": item, KEY_CHANGED: True} for item in self.new_keys]


def raw_at(config: dict, name: str):
    found = config
    for part in name.split("."):
        if not isinstance(found, dict) or part not in found:
            return None
        found = found[part]
    return found


def with_raw(config: dict, parts: list[str], value) -> dict:
    head, *rest = parts
    if rest:
        inner = config.get(head)
        value = with_raw(inner if isinstance(inner, dict) else {}, rest, value) if inner is not None or value is not None else None
    if value is None:
        return {name: kept for name, kept in config.items() if name != head}
    return {**config, head: value}


def visible_provider(provider: dict) -> dict:
    return {**{name: kept for name, kept in provider.items() if name not in ("key", "headers")},
            "has_key": bool(provider["key"]), "header_names": sorted(provider["headers"])}


class ConfigStore:
    def __init__(self, group: str):
        self.settings = catalogue.in_group(group)
        self.config = settings_file.read(models.CONFIG_FILE)

    def around(self) -> Around:
        return Around(self.config)

    def values(self) -> dict:
        return {setting.name: setting.shown(self.config) if setting.shown else raw_at(self.config, setting.name) for setting in self.settings}

    def mark(self) -> dict:
        return {setting.name: raw_at(self.config, setting.name) for setting in self.settings}

    def save(self, plan: Plan) -> None:
        expected, main_before = self.mark(), self.config.get("model")

        def changed(raw: dict) -> dict:
            if {setting.name: raw_at(raw, setting.name) for setting in self.settings} != expected:
                raise ChangedElsewhere
            for setting in self.settings:
                value = plan.after[setting.name]
                if value != plan.before[setting.name]:
                    earlier = raw_at(raw, setting.name)
                    stored = setting.stored(value, earlier) if setting.stored and value is not None else value
                    raw = with_raw(raw, setting.name.split("."), stored)
            return raw

        self.config = settings_file.change(models.CONFIG_FILE, changed)
        if self.config.get("model") != main_before:
            models.tell_pick_listeners(self.config["model"])


def connection_values(saved: dict) -> dict:
    return {"providers": {item: visible_provider(provider) for item, provider in online_models.usable_providers(saved).items()},
            "auto_model": saved.get("auto_model") or "", "takeover_model": saved.get("takeover_model") or ""}


class ConnectionStore:
    def __init__(self, _group: str):
        self.saved = online_models.read_saved()

    def around(self) -> Around:
        return Around({}, saved_providers=self.providers())

    def providers(self) -> dict:
        return online_models.usable_providers(self.saved)

    def values(self) -> dict:
        return connection_values(self.saved)

    def mark(self) -> dict:
        return self.saved

    def save(self, plan: Plan) -> None:
        def changed(saved: dict) -> dict:
            if saved != self.saved:
                raise ChangedElsewhere
            kept = {item: provider for item, provider in saved["providers"].items() if plan.private.get(item, provider) is not None}
            return {**saved, "providers": {**kept, **{item: provider for item, provider in plan.private.items() if provider is not None}},
                    **{name: plan.after[name] or "" for name in online_models.CHOICE_FIELDS}}

        online_models.change_saved(changed)
        self.saved = online_models.read_saved()


def store_for(group: str):
    return (ConnectionStore if group == catalogue.CONNECTIONS_GROUP else ConfigStore)(group)


def revision_of(store) -> str:
    written = json.dumps(store.mark(), sort_keys=True, ensure_ascii=False)
    return hmac.new(BRAIN_KEY.encode(), written.encode("utf-8", "surrogatepass"), hashlib.sha256).hexdigest()[:MARK_CHARS]


def is_same(setting: catalogue.Setting, first, second) -> bool:
    if setting.kind in catalogue.SETS and isinstance(first, list) and isinstance(second, list):
        return len(first) == len(second) and all(entry in second for entry in first)
    return type(first) is type(second) and first == second


def changes_between(before: dict, after: dict) -> list[dict]:
    changes = []
    for name in before.keys() & after.keys() & catalogue.SETTINGS.keys():
        setting = catalogue.SETTINGS[name]
        if not is_same(setting, before[name], after[name]):
            changes += changes_of(setting, before[name], after[name])
    order = list(catalogue.SETTINGS)
    return sorted(changes, key=lambda change: order.index(change["setting"]))


def changes_of(setting: catalogue.Setting, before, after) -> list[dict]:
    if setting.kind in catalogue.TABLES and is_table_or_none(before) and is_table_or_none(after):
        was, now = before or {}, after or {}
        return [{"setting": setting.name, "item": item, "before": was.get(item), "after": now.get(item)}
                for item in sorted({*was, *now}) if was.get(item) != now.get(item)]
    if setting.kind in catalogue.SETS and is_list_or_none(before) and is_list_or_none(after):
        gone, new = catalogue.removed(before, after), catalogue.added(before, after)
        return [{"setting": setting.name, "removed": gone, "added": new}] if gone or new else []
    return [{"setting": setting.name, "before": before, "after": after}]


def is_table_or_none(value) -> bool:
    return value is None or isinstance(value, dict)


def is_list_or_none(value) -> bool:
    return value is None or isinstance(value, list)


def checked_table(setting: catalogue.Setting, before: dict, value, around: Around, plan: Plan, problems: dict) -> dict:
    if not isinstance(value, dict):
        problems[setting.name] = SEVERAL_ANSWERS
        return before
    after = {}
    for item, given in value.items():
        if item in before and given == before[item]:
            after[item] = given
            continue
        try:
            after[item] = checked_item(setting, item, given, around, plan)
        except NotAllowed as refusal:
            problems[f"{setting.name}{ITEM_SEPARATOR}{item}"] = str(refusal)
    if setting.kind == catalogue.CONNECTIONS:
        around.private.update({item: None for item in before if item not in value})
        if len(value) > online_models.MOST_PROVIDERS:
            problems[setting.name] = f"Arty can hold at most {online_models.MOST_PROVIDERS} connections."
    if setting.kind == catalogue.HOME_DEVICES and len(value) > setting.limits["most"]:
        problems[setting.name] = f"Arty can use at most {setting.limits['most']} devices. Untick some first."
    return after


def has_new_secrets(earlier: dict, now: dict) -> bool:
    return bool(catalogue.new_secrets(earlier, now))


def checked_item(setting: catalogue.Setting, item: str, given, around: Around, plan: Plan):
    cleaned = setting.clean(given, around, item)
    if setting.kind != catalogue.CONNECTIONS:
        return cleaned
    around.private[item] = cleaned
    earlier = around.saved_providers.get(item)
    if earlier and has_new_secrets(earlier, cleaned):
        plan.new_keys.append(item)
    return visible_provider(cleaned)


def checked_value(setting: catalogue.Setting, before, value, around: Around, plan: Plan, problems: dict):
    given = setting.default if value is None else value
    if setting.kind in catalogue.TABLES:
        checked = checked_table(setting, before if isinstance(before, dict) else {}, given, around, plan, problems)
    else:
        try:
            if setting.kind in catalogue.LISTS:
                checked = setting.clean(given, around, before if isinstance(before, list) else [])
            else:
                checked = setting.clean(given, around)
        except NotAllowed as refusal:
            problems[setting.name] = str(refusal)
            return before
    has_an_older_list = setting.kind == catalogue.HOME_DEVICES
    return None if value is None and not has_an_older_list else checked


def planned(store, values: dict) -> Plan:
    before, around, problems = store.values(), store.around(), {}
    plan = Plan(before, dict(before), around.private)
    problems.update({str(name): UNKNOWN_SETTING for name in values if name not in before})
    for name in before:
        if name in values and not is_same(catalogue.SETTINGS[name], before[name], values[name]):
            plan.after[name] = checked_value(catalogue.SETTINGS[name], before[name], values[name], around, plan, problems)
    for name, reason in disagreements(plan).items():
        problems.setdefault(name, reason)
    if problems:
        raise Refused(problems)
    plan.asks = asks_for(plan, around)
    return plan


def disagreements(plan: Plan) -> dict[str, str]:
    before, after = plan.before, plan.after
    if "arty_models" not in after or not any(before[name] != after[name] for name in ("model", "arty_models", "helper_models")):
        return {}
    allowed, found = after["arty_models"] or [], {}
    if allowed and not is_listed(after["model"], allowed):
        found["model" if before["model"] != after["model"] else "arty_models"] = MAIN_NOT_ALLOWED
    if is_listed(after["model"], after["helper_models"] or []):
        found["helper_models" if before["helper_models"] != after["helper_models"] else "model"] = MAIN_IS_A_HELPER
    for name in PICKED_FROM_ALLOWED:
        if allowed and after[name] and is_listed(after[name], catalogue.removed(before["arty_models"], allowed)):
            found.setdefault("arty_models", STILL_IN_USE.format(name=after[name], label=catalogue.SETTINGS[name].label.lower()))
    return found


def is_listed(model, names: list) -> bool:
    return isinstance(model, str) and (model in names or model.removesuffix(models.LATEST_TAG) in names)


def asks_for(plan: Plan, around: Around) -> list[dict]:
    asks = []
    for name, after in plan.after.items():
        setting, before = catalogue.SETTINGS[name], plan.before[name]
        has_changed = not is_same(setting, before, after) or setting.kind == catalogue.CONNECTIONS and bool(plan.new_keys)
        if has_changed and \
                (sentence := catalogue.weakening(setting, or_default(setting, before), or_default(setting, after), around)):
            asks.append({"setting": name, "sentence": sentence})
    return asks


def asks_between(before: dict, after: dict) -> list[dict]:
    was, now = online_models.usable_providers(before), online_models.usable_providers(after)
    around = Around({}, saved_providers=was, private=now)
    new_keys = [item for item in now if item in was and has_new_secrets(was[item], now[item])]
    return asks_for(Plan(connection_values(before), connection_values(after), around.private, new_keys), around)


def or_default(setting: catalogue.Setting, value):
    return setting.default if value is None else value


def without(entries, gone: list) -> list:
    return [entry for entry in entries or [] if entry not in gone]


def undone_values(now: dict, version: dict, keys: dict) -> dict:
    values = {}
    for change in version["changes"]:
        name = change["setting"]
        if name not in now:
            continue
        current = values.get(name, now[name])
        if KEY_CHANGED in change:
            continue
        if "item" in change:
            table = current or {}
            earlier = put_back(table.get(change["item"]), change["before"], change["after"])
            values[name] = with_item(table, change["item"], earlier, keys)
        elif "removed" in change:
            values[name] = without(current, change["added"]) + without(change["removed"], current or [])
        else:
            values[name] = put_back(current, change["before"], change["after"])
    if not values and any(KEY_CHANGED in change for change in version["changes"]):
        raise Refused({"providers": NEW_KEY_STAYS})
    return values


def put_back(now, before, after):
    if now != after:
        if after is None and isinstance(before, dict):
            return now
        if all(isinstance(value, dict) for value in (now, before, after)):
            return fields_put_back(now, before, after)
        if all(map(is_list_or_none, (now, before, after))):
            return entries_put_back(now or [], before or [], after or [])
    return before


def fields_put_back(now: dict, before: dict, after: dict) -> dict:
    merged = dict(now)
    for name in [name for name in {**before, **after} if before.get(name) != after.get(name)]:
        given = [by_model(fields.get(name)) if name == "models" else fields.get(name) for fields in (now, before, after)]
        value = put_back(*given)
        merged[name] = list(value.values()) if name == "models" else value
    return {name: value for name, value in merged.items() if value is not None or name in before}


def by_model(listed: list[dict]) -> dict:
    return {model["model"]: model for model in listed}


def entries_put_back(now: list, before: list, after: list) -> list:
    entries = without(now, without(after, before))
    shared = [entry for entry in entries if entry in before]
    if shared == [entry for entry in after if entry in shared]:
        in_the_old_order = iter([entry for entry in before if entry in shared])
        entries = [next(in_the_old_order, entry) if entry in shared else entry for entry in entries]
    for place, entry in enumerate(before):
        if entry not in after and entry not in entries:
            entries.insert(max((entries.index(earlier) + 1 for earlier in before[:place] if earlier in entries), default=0), entry)
    return entries


def with_item(table: dict, item: str, before, keys: dict) -> dict:
    if before == table.get(item):
        return table
    if before is None:
        return {name: kept for name, kept in table.items() if name != item}
    has_typed_key = isinstance(before, dict) and isinstance(keys.get(item), str) and keys[item]
    return {**table, item: {**before, "key": keys[item]} if has_typed_key else before}


def note_outside_changes(store, group: str) -> dict:
    saved, values = settings_versions.book(), store.values()
    last = saved["last"].get(group)
    if last == values:
        return saved
    changes = changes_between(last, values) if last is not None else []
    noted = settings_versions.noted(saved, group, values, changes, settings_versions.OUTSIDE_LABEL, settings_versions.OUTSIDE)
    settings_versions.write(noted)
    return noted


def opened(group: str, revision):
    store = store_for(group)
    if revision != revision_of(store):
        raise ChangedElsewhere
    return store


def look(group: str, values: dict) -> Plan:
    with settings_file.lock:
        return planned(store_for(group), values)


def look_at_undo(version_id: int, keys: dict) -> tuple[str, Plan, str]:
    with settings_file.lock:
        version = kept_version(version_id)
        store = store_for(version["group"])
        return version["group"], planned(store, undone_values(store.values(), version, keys)), revision_of(store)


def kept_version(version_id: int) -> dict:
    version = settings_versions.one(settings_versions.book(), version_id)
    if version is None or version.get("group") not in catalogue.GROUPS:
        raise NoSuchVersion(NO_SUCH_VERSION)
    return version


def save(group: str, revision, values: dict, permitted, who: str) -> str:
    with settings_file.lock:
        store = opened(group, revision)
        return carried_out(store, group, planned(store, values), permitted, who, settings_versions.APP)


def undo(version_id: int, revision, keys: dict, permitted, who: str) -> tuple[str, str]:
    with settings_file.lock:
        version = kept_version(version_id)
        group = version["group"]
        store = opened(group, revision)
        values = undone_values(store.values(), version, keys)
        plan = planned(store, values)
        headers_gone = told_of_lost_headers(values, plan)
        if not plan.changes:
            raise Refused({"version": headers_gone or NOTHING_TO_UNDO})
        warning = carried_out(store, group, plan, permitted, who, settings_versions.UNDO, version_id)
        return group, " ".join(filter(None, (warning, headers_gone)))


def told_of_lost_headers(wanted: dict, plan: Plan) -> str:
    told = []
    for item, provider in wanted.get("providers", {}).items():
        lost = without(provider.get("header_names"), plan.after["providers"][item]["header_names"])
        told += [HEADERS_STAY_GONE.format(name=provider["name"], headers=", ".join(lost))] if lost else []
    return " ".join(told)


def saved_with_its_mark(store, group: str, plan: Plan) -> dict:
    before = note_outside_changes(store, group)
    if group != catalogue.HOME_GROUP:
        store.save(plan)
        return before
    marked = settings_versions.marked_as_saved(before, (change["setting"] for change in plan.changes))
    settings_versions.write(marked)
    try:
        store.save(plan)
    except OSError:
        settings_versions.write(before)
        raise
    return marked


def carried_out(store, group: str, plan: Plan, permitted, who: str, source: str, undone: int | None = None) -> str:
    if not plan.changes:
        return ""
    permitted(plan.asks)
    saved = saved_with_its_mark(store, group, plan)
    values = store.values()
    changes = changes_between(plan.before, values) + [change for change in plan.changes if KEY_CHANGED in change]
    try:
        settings_versions.write(settings_versions.noted(saved, group, values, changes, who, source, undone))
    except OSError as error:
        log.error("settings: %s was saved, but its history wasn't: %s", group, error)
        return HISTORY_NOT_WRITTEN
    log.info("settings: %s changed %s", who, ", ".join(sorted({change["setting"] for change in changes})))
    return ""


def listed_versions() -> list[dict]:
    with settings_file.lock:
        saved = settings_versions.book()
        for group in catalogue.GROUPS:
            saved = note_outside_changes(store_for(group), group)
    return list(reversed(saved["versions"]))

