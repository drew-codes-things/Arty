import json
import logging
import urllib.error

import connection_test
import connections
import engine_pulls
import home_assistant
import model_levels
import models
import online_models
import settings_book
import settings_catalogue as catalogue
import settings_checks
import settings_file
import settings_versions
import setup_state

from api_keys import is_main_key
from engine_extras import Trouble
from prompting import local_zone

log = logging.getLogger("brain")

ROUTE = ["v1", "settings"]
NEEDS_MAIN_KEY = "only Arty's own key can see or change these settings"
SWITCHED_OFF = ("Changing settings here is switched off. To allow it, run this in a terminal on the machine Arty runs on: {command}. No app and no "
                "chat can switch it on.")
TYPE_THE_KEY = "Type Arty's own key to confirm it is you."
WRONG_KEY = "That isn't Arty's own key, so nothing was saved."
BAD_VALUES = "values must be an object of settings and their new values"
BAD_KEYS = "keys must be an object"
BAD_TEST = "send the connection's short name as id and its fields as provider"
BROKEN_CHARACTER = "One of the names or values has a character that can't be saved. Type it again."
NOT_WRITTEN = "Arty's server couldn't write its files, so nothing was changed. Its disk may be full."
NO_SUCH_MODEL = "That model isn't in this connection."
NOT_FOUND = 404, {"error": {"message": "not found"}}
NEEDS_YES_TYPE, NEEDS_KEY_TYPE, CHANGED_TYPE = "needs_yes", "needs_key", "changed_elsewhere"
version_keepers: dict = {}


class NeedsKey(Exception):
    def __init__(self, message: str, asks: list[dict]):
        super().__init__(message)
        self.asks = asks


def refused(status: int, message: str, **more) -> tuple[int, dict]:
    return status, {"error": {"message": message}, **more}


def is_switched_on() -> bool:
    return settings_file.read(models.CONFIG_FILE).get(catalogue.IN_APPS_SWITCH) is True


def why_not() -> str:
    return "" if is_switched_on() else SWITCHED_OFF.format(command=setup_state.apps_command_here(setup_state.ON))


def overview() -> dict:
    reason = why_not()
    return {"groups": [{"id": group, "label": label} for group, label in catalogue.GROUPS.items()], "can_change": not reason,
            "why_not": reason, "safety_floors": list(catalogue.SAFETY_FLOORS),
            "file_only": catalogue.file_only(), "services": catalogue.services()}


def shown_setting(setting: catalogue.Setting, value) -> dict:
    shown = {"name": setting.name, "label": setting.label, "help": setting.help, "kind": setting.kind,
             "value": setting.default if value is None else value, "is_set": value is not None, "limits": setting.limits,
             "fixed": list(setting.fixed), "changed_by": setting.changed_by, "needs_restart": setting.needs_restart}
    if setting.kind == catalogue.RULES:
        shown["readings"] = [settings_checks.reading_of(rule) for rule in shown["value"] if isinstance(rule, str)]
    return shown


def group_view(group: str) -> dict:
    store = settings_book.store_for(group)
    values, reason = store.values(), why_not()
    view = {"group": group, "label": catalogue.GROUPS[group], "revision": settings_book.revision_of(store), "can_change": not reason,
            "why_not": reason,
            "settings": [shown_setting(catalogue.SETTINGS[name], value) for name, value in values.items()]}
    if group == catalogue.CONNECTIONS_GROUP:
        return {**view, "styles": list(online_models.STYLE_PATHS), "reply_limit_fields": list(online_models.REPLY_LIMIT_FIELDS)}
    if group == catalogue.HOME_GROUP:
        return {**view, **home_assistant.page_of(values[home_assistant.APP_SETTING])}
    return {**view, **engine_view(), **(main_model_view() if group == catalogue.MODELS_GROUP else {})}


def main_model_view() -> dict:
    model = connections.load_config().get("model", "")
    return {"main_model": {"model": model, "label": models.display_name(model), "tier_words": model_levels.shown(model)["tier_words"]}}


def engine_view() -> dict:
    try:
        installed = models.engine_models()
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.warning("settings: couldn't list the engine's models: %s", error)
        return {"engine_answers": False, "models": []}
    return {"engine_answers": True, "models": [
        {"name": model["name"], "label": models.display_name(model["name"]), "bytes": model["bytes"], "chats": not model["embedding"],
         "tools": model["tools"], "vision": model["vision"], "audio": model.get("audio", False),
         "context_length": model.get("context_length", 0), "available": models.is_available(model),
         "tier_label": model_levels.tier_label(model["name"])}
        for model in installed if not models.is_remote(model["name"])]}


def shown_changes(changes: list[dict]) -> list[dict]:
    return [{**change, "label": catalogue.SETTINGS[change["setting"]].label} for change in changes if change["setting"] in catalogue.SETTINGS]


def shown_plan(plan: settings_book.Plan) -> dict:
    return {"ok": True, "changes": shown_changes(plan.changes), "asks": plan.asks, "needs_key": bool(plan.asks)}


def shown_versions() -> dict:
    return {"versions": [shown_version(version) for version in settings_book.listed_versions()]}


def shown_version(version: dict) -> dict:
    if keeper := version_keepers.get(version["group"]):
        return keeper.shown_version(version)
    return {**version, "changes": shown_changes(version["changes"]), "group_label": catalogue.GROUPS.get(version["group"], "")}


def kept_elsewhere(version_id: int) -> tuple | None:
    version = settings_versions.one(settings_versions.book(), version_id)
    keeper = version_keepers.get(version.get("group")) if version else None
    return (keeper, version) if keeper else None


def agreed_in(body: dict) -> list:
    return body["agreed"] if isinstance(body.get("agreed"), list) else []


def require_typed_key(body: dict, asks: list[dict]) -> None:
    typed = body.get("owner_key")
    if not isinstance(typed, str) or not typed.strip():
        raise NeedsKey(TYPE_THE_KEY, asks)
    if not is_main_key(f"Bearer {typed.strip()}"):
        raise NeedsKey(WRONG_KEY, asks)


def permission_for(body: dict):
    def permitted(asks: list[dict]) -> None:
        if not asks:
            return
        if any(ask["sentence"] not in agreed_in(body) for ask in asks):
            raise settings_book.NeedsYes(asks)
        require_typed_key(body, asks)
    return permitted


def an_object(value, refusal: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(refusal)
    return value


def without_broken_characters(body: dict) -> dict:
    try:
        json.dumps(body, ensure_ascii=False).encode()
    except UnicodeEncodeError:
        raise ValueError(BROKEN_CHARACTER) from None
    return body


def permit_a_private_address(body: dict, address: str) -> None:
    sentence = connection_test.question_about(address)
    if sentence and sentence not in agreed_in(body):
        raise settings_book.NeedsYes([{"setting": "providers", "sentence": sentence}])


def tested(body: dict) -> dict:
    if not isinstance(body.get("id"), str):
        raise ValueError(BAD_TEST)
    around = settings_book.store_for(catalogue.CONNECTIONS_GROUP).around()
    provider = settings_checks.provider(an_object(body.get("provider"), BAD_TEST), around, body["id"])
    wanted = body.get("model") or provider["models"][0]["model"]
    model = next((model for model in provider["models"] if model["model"] == wanted), None)
    if model is None:
        raise settings_checks.NotAllowed(NO_SUCH_MODEL)
    connection_test.refuse_too_many_tests()
    permit_a_private_address(body, provider["address"])
    return connection_test.tried(body["id"], provider, model, local_zone(connections.load_config()))


def saved_view(group: str, warning: str) -> dict:
    return {**group_view(group), "saved": True, "warning": warning}


def changed(method: str, rest: list[str], body: dict, label) -> dict | None:
    match method, rest:
        case "PUT", [group] if group in catalogue.GROUPS:
            values = an_object(body.get("values"), BAD_VALUES)
            return saved_view(group, settings_book.save(group, body.get("revision"), values, permission_for(body), label(body)))
        case "POST", [group, "check"] if group in catalogue.GROUPS:
            return shown_plan(settings_book.look(group, an_object(body.get("values"), BAD_VALUES)))
        case "POST", [catalogue.CONNECTIONS_GROUP, "test"]:
            return tested(body)
        case "POST", ["versions", number, "check"] if number.isdigit() and (kept := kept_elsewhere(int(number))):
            keeper, version = kept
            return keeper.look_at_undo(version)
        case "POST", ["versions", number, "undo"] if number.isdigit() and (kept := kept_elsewhere(int(number))):
            keeper, version = kept
            return keeper.undo(version, body.get("revision"), label(body))
        case "POST", ["versions", number, "check"] if number.isdigit():
            group, plan, revision = settings_book.look_at_undo(int(number), an_object(body.get("keys", {}), BAD_KEYS))
            return {**shown_plan(plan), "group": group, "revision": revision}
        case "POST", ["versions", number, "undo"] if number.isdigit():
            keys = an_object(body.get("keys", {}), BAD_KEYS)
            return saved_view(*settings_book.undo(int(number), body.get("revision"), keys, permission_for(body), label(body)))
    return None


def answered(method: str, rest: list[str], body, label) -> tuple[int, dict]:
    if method == "GET":
        if not rest:
            return 200, overview()
        if rest == ["versions"]:
            return 200, shown_versions()
        return (200, group_view(rest[0])) if len(rest) == 1 and rest[0] in catalogue.GROUPS else NOT_FOUND
    if reason := why_not():
        return refused(403, reason)
    found = changed(method, rest, without_broken_characters(body or {}), label)
    return (200, found) if found is not None else NOT_FOUND


def asked_back(asked: settings_book.NeedsYes | NeedsKey) -> tuple[int, dict]:
    status, kind = (403, NEEDS_KEY_TYPE) if isinstance(asked, NeedsKey) else (409, NEEDS_YES_TYPE)
    return refused(status, str(asked), type=kind, asks=asked.asks)


def answer(method: str, rest: list[str], body, label) -> tuple[int, dict]:
    try:
        return answered(method, rest, body, label)
    except settings_book.Refused as refusal:
        return refused(400, str(refusal), problems=refusal.problems)
    except settings_book.ChangedElsewhere:
        return refused(409, settings_book.CHANGED_ELSEWHERE, type=CHANGED_TYPE)
    except (settings_book.NeedsYes, NeedsKey) as asked:
        return asked_back(asked)
    except settings_book.NoSuchVersion as missing:
        return refused(404, str(missing))
    except settings_book.EDITABLE_FAILURES as error:
        return refused(503, str(error))
    except Trouble as trouble:
        return refused(trouble.status, str(engine_pulls.in_our_words(trouble)))
    except connection_test.TooManyTests as error:
        return refused(429, str(error))
    except OSError as error:
        log.error("settings: a file couldn't be written: %s", error)
        return refused(503, NOT_WRITTEN)
    except ValueError as error:
        return refused(400, str(error))
