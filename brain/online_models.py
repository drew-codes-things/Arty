import hashlib
import json
import logging
import os
import re
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import app_settings
import given_trust
import secret_scrub

log = logging.getLogger("brain.online_models")

FILE_SETTING = "ONLINE_MODELS_FILE"
LIVE_FILE = "/srv/ai/secrets/online-models.json"
FILE_MODE = 0o600
ONLINE_PREFIX = "remote/online/"
CHAT_STYLE, MESSAGES_STYLE = "chat", "messages"
STYLE_PATHS = {CHAT_STYLE: "/chat/completions", MESSAGES_STYLE: "/messages"}
REPLY_LIMIT_FIELDS = ("max_tokens", "max_completion_tokens")
PROVIDER_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
HEADER_NAME = re.compile(r"[A-Za-z0-9-]{1,64}")
RESERVED_HEADERS = frozenset({"authorization", "x-api-key", "host", "content-length", "content-type", "accept",
                              "transfer-encoding", "connection", "accept-encoding"})
PROVIDER_FIELDS = frozenset({"name", "address", "style", "key", "headers", "models", "monthly_cap", "timeout_seconds",
                             "reply_limit_field"})
MODEL_FIELDS = frozenset({"model", "label", "input_price", "output_price"})
CHOICE_FIELDS = frozenset({"auto_model", "takeover_model"})
TRUSTED, ACCOUNT, ANSWERS_AS, MARK = "trusted", "account", "answers_as", "mark"
MOST_PROVIDERS = 20
MOST_MODELS = 30
MOST_HEADERS = 10
MOST_LABEL_CHARS = 60
MOST_MODEL_CHARS = 200
MOST_ADDRESS_CHARS = 500
FEWEST_KEY_CHARS = 8
MOST_KEY_CHARS = 1000
MOST_MONEY = 1_000_000
FEWEST_TIMEOUT_SECONDS, MOST_TIMEOUT_SECONDS, DEFAULT_TIMEOUT_SECONDS = 1, 600, 60
UNREADABLE = "the saved online models can't be read, so nothing was changed"

_lock = threading.Lock()


class OnlineModelError(ValueError):
    pass


class NoSuchProvider(LookupError):
    pass


class UnreadableSettings(OSError):
    pass


@dataclass(frozen=True)
class Choice:
    name: str
    model: str
    label: str
    provider: str
    address: str
    style: str
    key: str = field(repr=False)
    headers: dict = field(repr=False, default_factory=dict)
    input_price: float | None = None
    output_price: float | None = None
    monthly_cap: float | None = None
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    reply_limit_field: str = REPLY_LIMIT_FIELDS[0]
    provider_name: str = ""

    @property
    def has_prices(self) -> bool:
        return self.input_price is not None and self.output_price is not None


def settings_path() -> Path:
    return Path(os.environ.get(FILE_SETTING) or LIVE_FILE)


def read_saved() -> dict:
    try:
        saved = json.loads(settings_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"providers": {}}
    except (OSError, ValueError) as error:
        raise UnreadableSettings(f"{UNREADABLE} ({type(error).__name__})") from None
    if not isinstance(saved, dict) or not isinstance(saved.get("providers"), dict):
        raise UnreadableSettings(UNREADABLE)
    for provider in saved["providers"].values():
        secret_scrub.remember_values(secrets_of(provider))
    return saved


def saved_or_nothing() -> dict:
    try:
        saved = read_saved()
        return {**saved, "providers": usable_providers(saved)}
    except UnreadableSettings as error:
        log.warning("online models are off: %s", error)
        return {"providers": {}}


def secrets_of(provider) -> list[str]:
    if not isinstance(provider, dict):
        return []
    headers = provider.get("headers")
    values = [provider.get("key"), *(headers.values() if isinstance(headers, dict) else [])]
    return [value for value in values if isinstance(value, str) and len(value) >= FEWEST_KEY_CHARS]


def usable_provider(provider_id: str, provider) -> dict | None:
    try:
        models = [{**model, "label": model.get("label") or None} for model in provider["models"]]
        return cleaned_provider({**provider, "models": models}, None)
    except (OnlineModelError, KeyError, TypeError, AttributeError) as error:
        log.warning("the saved online provider %s is skipped, as it can't be read: %s", provider_id, type(error).__name__)
        return None


def usable_providers(saved: dict) -> dict:
    checked = {provider_id: usable_provider(provider_id, provider) for provider_id, provider in saved["providers"].items()}
    return {provider_id: provider for provider_id, provider in checked.items() if provider is not None}


def write_saved(saved: dict) -> None:
    given_trust.keep_only({name: record[MARK] for name, record in saved.get(TRUSTED, {}).items()})
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".new")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(saved, file)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, FILE_MODE)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def full_name(provider_id: str, model: str) -> str:
    return f"{ONLINE_PREFIX}{provider_id}/{model}"


def choice_of(provider_id: str, provider: dict, model: dict) -> Choice:
    return Choice(name=full_name(provider_id, model["model"]), model=model["model"],
                  label=model.get("label") or f"{model['model']} ({provider['name']})", provider=provider_id,
                  address=provider["address"], style=provider["style"], key=provider.get("key") or "",
                  headers=dict(provider.get("headers") or {}), input_price=model.get("input_price"),
                  output_price=model.get("output_price"), monthly_cap=provider.get("monthly_cap"),
                  timeout_seconds=provider.get("timeout_seconds") or DEFAULT_TIMEOUT_SECONDS,
                  reply_limit_field=provider.get("reply_limit_field") or REPLY_LIMIT_FIELDS[0], provider_name=provider["name"])


def choices_in(providers: dict) -> list[Choice]:
    return [choice_of(provider_id, provider, model) for provider_id, provider in providers.items() for model in provider["models"]]


def choices() -> list[Choice]:
    return choices_in(saved_or_nothing()["providers"])


def account_of(choice: Choice) -> str:
    account = [choice.name, choice.address, choice.style, choice.key, sorted(choice.headers.items())]
    return hashlib.sha256(json.dumps(account).encode()).hexdigest()


def accounts_in(saved: dict) -> dict[str, str]:
    return {choice.name: account_of(choice) for choice in choices_in(usable_providers(saved))}


def trust_in(saved: dict) -> dict:
    records = saved.get(TRUSTED)
    if not isinstance(records, dict) or not records:
        return {}
    marks, accounts = given_trust.marks(), accounts_in(saved)
    return {name: record for name, record in records.items()
            if name in accounts and name in marks and isinstance(record, dict) and record.get(ACCOUNT) == accounts[name]
            and record.get(MARK) == marks[name]}


def trust_of(choice: Choice) -> dict | None:
    record = trust_in(saved_or_nothing()).get(choice.name)
    return record if record and record[ACCOUNT] == account_of(choice) else None


def find(name) -> Choice | None:
    if not isinstance(name, str) or not name.startswith(ONLINE_PREFIX):
        return None
    return next((choice for choice in choices() if choice.name == name), None)


def listed_entry(choice: Choice) -> dict:
    return {"name": choice.name, "bytes": 0, "billions": 0.0, "quantization": "", "tools": True, "vision": False,
            "audio": False, "embedding": False, "thinking": False, "context_length": 0, "available": True, "digest": "",
            "label": choice.label, "restricted": False}


def entry(name: str) -> dict | None:
    choice = find(name)
    return listed_entry(choice) if choice else None


def entries() -> list[dict]:
    return [listed_entry(choice) for choice in choices()]


def addresses() -> list[str]:
    return [provider["address"] for provider in saved_or_nothing()["providers"].values()]


def auto_choice() -> Choice | None:
    return find(saved_or_nothing().get("auto_model"))


def takeover_choice() -> Choice | None:
    return find(saved_or_nothing().get("takeover_model"))


def only_known_fields(raw, known: frozenset, what: str) -> dict:
    if not isinstance(raw, dict):
        raise OnlineModelError(f"{what} must be an object")
    if unknown := sorted(str(name) for name in raw if name not in known):
        raise OnlineModelError(f"{what} has fields I don't know: {', '.join(unknown)[:MOST_LABEL_CHARS]}")
    return raw


def cleaned_label(raw, what: str) -> str:
    text = raw.strip() if isinstance(raw, str) else ""
    if not text or len(text) > MOST_LABEL_CHARS or not text.isprintable():
        raise OnlineModelError(f"{what} must be 1 to {MOST_LABEL_CHARS} printable characters")
    return text


def is_plain_word(text: str) -> bool:
    return text.isascii() and text.isprintable() and " " not in text


def cleaned_address(raw, style: str) -> str:
    text = raw.strip() if isinstance(raw, str) else ""
    refusal = OnlineModelError("address must be https (or http on this machine or the home network), with no user name, "
                               "question mark or # in it")
    if not text or len(text) > MOST_ADDRESS_CHARS or not is_plain_word(text) or "\\" in text:
        raise refusal
    try:
        parts = urlsplit(text)
        has_valid_port = parts.port is None or parts.port > 0
    except ValueError:
        raise refusal from None
    if not has_valid_port or "@" in parts.netloc or "?" in text or "#" in text or not app_settings.is_safe_address(text):
        raise refusal
    return text.rstrip("/").removesuffix(STYLE_PATHS[style]).rstrip("/")


def origin_of(address: str) -> tuple:
    parts = urlsplit(address)
    return parts.scheme, parts.hostname, parts.port


def cleaned_key(raw, address: str) -> str:
    if raw in (None, ""):
        if app_settings.is_local_host(urlsplit(address).hostname or ""):
            return ""
        raise OnlineModelError("send the key: it is needed for a new address")
    if not isinstance(raw, str) or not is_plain_word(raw) or not FEWEST_KEY_CHARS <= len(raw) <= MOST_KEY_CHARS:
        raise OnlineModelError(f"key must be {FEWEST_KEY_CHARS} to {MOST_KEY_CHARS} plain ASCII characters without spaces")
    return raw


def cleaned_headers(raw) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > MOST_HEADERS:
        raise OnlineModelError(f"headers must be an object with at most {MOST_HEADERS} names")
    for name, value in raw.items():
        if not HEADER_NAME.fullmatch(name) or name.lower() in RESERVED_HEADERS:
            raise OnlineModelError("headers can't set the key, host or content headers, and names use letters, digits and -")
        if not isinstance(value, str) or not value or not value.isascii() or not value.isprintable():
            raise OnlineModelError("each header value must be plain printable text")
    return dict(raw)


def cleaned_money(raw, what: str) -> float | None:
    if raw is None:
        return None
    is_number = isinstance(raw, (int, float)) and not isinstance(raw, bool)
    if not is_number or not 0 <= raw <= MOST_MONEY:
        raise OnlineModelError(f"{what} must be a number from 0 to {MOST_MONEY}, or null")
    return raw


def cleaned_model(raw) -> dict:
    raw = only_known_fields(raw, MODEL_FIELDS, "each model")
    model = raw.get("model")
    if not isinstance(model, str) or not is_plain_word(model) or not 0 < len(model) <= MOST_MODEL_CHARS:
        raise OnlineModelError("each model needs its model name, without spaces")
    label = cleaned_label(raw["label"], "label") if raw.get("label") is not None else ""
    return {"model": model, "label": label, "input_price": cleaned_money(raw.get("input_price"), "input_price"),
            "output_price": cleaned_money(raw.get("output_price"), "output_price")}


def cleaned_models(raw) -> list[dict]:
    if not isinstance(raw, list) or not 0 < len(raw) <= MOST_MODELS:
        raise OnlineModelError(f"models must list 1 to {MOST_MODELS} models")
    cleaned = [cleaned_model(model) for model in raw]
    if len({model["model"] for model in cleaned}) != len(cleaned):
        raise OnlineModelError("each model can be listed once")
    return cleaned


def cleaned_timeout(raw) -> float:
    is_number = isinstance(raw, (int, float)) and not isinstance(raw, bool)
    if not is_number or not FEWEST_TIMEOUT_SECONDS <= raw <= MOST_TIMEOUT_SECONDS:
        raise OnlineModelError(f"timeout_seconds must be {FEWEST_TIMEOUT_SECONDS} to {MOST_TIMEOUT_SECONDS}")
    return raw


def cleaned_provider(raw, earlier: dict | None) -> dict:
    raw = only_known_fields(raw, PROVIDER_FIELDS, "an online model provider")
    style = raw.get("style")
    if not isinstance(style, str) or style not in STYLE_PATHS:
        raise OnlineModelError(f"style must be one of: {', '.join(STYLE_PATHS)}")
    address = cleaned_address(raw.get("address"), style)
    kept = earlier if earlier and origin_of(earlier["address"]) == origin_of(address) else {}
    limit_field = raw.get("reply_limit_field", REPLY_LIMIT_FIELDS[0])
    if limit_field not in REPLY_LIMIT_FIELDS:
        raise OnlineModelError(f"reply_limit_field must be one of: {', '.join(REPLY_LIMIT_FIELDS)}")
    return {"name": cleaned_label(raw.get("name"), "name"), "address": address, "style": style,
            "key": cleaned_key(raw["key"] if "key" in raw else kept.get("key"), address),
            "headers": cleaned_headers(raw["headers"] if "headers" in raw else kept.get("headers")),
            "models": cleaned_models(raw.get("models")), "monthly_cap": cleaned_money(raw.get("monthly_cap"), "monthly_cap"),
            "timeout_seconds": cleaned_timeout(raw.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)),
            "reply_limit_field": limit_field}


def with_choices_that_exist(saved: dict) -> dict:
    known = {full_name(provider_id, model["model"]) for provider_id, provider in usable_providers(saved).items()
             for model in provider["models"]}
    return {**saved, **{name: saved.get(name) if saved.get(name) in known else "" for name in CHOICE_FIELDS}, TRUSTED: trust_in(saved)}


def with_trust(saved: dict, choice: Choice, record: dict | None) -> dict:
    others = {name: kept for name, kept in trust_in(saved).items() if name != choice.name}
    is_current = accounts_in(saved).get(choice.name) == account_of(choice)
    given = {choice.name: {**record, MARK: given_trust.new_mark()}} if record and is_current else {}
    return {**with_choices_that_exist(saved), TRUSTED: {**others, **given}}


def save_trust(choice: Choice, is_trusted: bool) -> None:
    with _lock:
        write_saved(with_trust(read_saved(), choice, {ACCOUNT: account_of(choice), ANSWERS_AS: ""} if is_trusted else None))


def change_trust(choice: Choice, answers_as: str | None) -> None:
    with _lock:
        saved = read_saved()
        record = trust_in(saved).get(choice.name)
        if record and record[ACCOUNT] == account_of(choice):
            write_saved(with_trust(saved, choice, {**record, ANSWERS_AS: answers_as} if answers_as else None))


def change_saved(changed) -> None:
    with _lock:
        write_saved(with_choices_that_exist(changed(read_saved())))


def without_a_question(_before: dict, _after: dict) -> None:
    return


def write_if_permitted(before: dict, after: dict, permitted) -> None:
    permitted(before, after)
    write_saved(after)


def save_provider(provider_id: str, raw, permitted=without_a_question) -> None:
    if not PROVIDER_ID.fullmatch(provider_id):
        raise OnlineModelError("the provider id must be 1 to 32 small letters, digits or -")
    with _lock:
        saved = read_saved()
        providers = dict(saved["providers"])
        if provider_id not in providers and len(providers) >= MOST_PROVIDERS:
            raise OnlineModelError(f"at most {MOST_PROVIDERS} online model providers")
        providers[provider_id] = cleaned_provider(raw, usable_providers(saved).get(provider_id))
        secret_scrub.remember_values(secrets_of(providers[provider_id]))
        write_if_permitted(saved, with_choices_that_exist({**saved, "providers": providers}), permitted)


def delete_provider(provider_id: str, permitted=without_a_question) -> None:
    with _lock:
        saved = read_saved()
        if provider_id not in saved["providers"]:
            raise NoSuchProvider(provider_id)
        left = {name: provider for name, provider in saved["providers"].items() if name != provider_id}
        write_if_permitted(saved, with_choices_that_exist({**saved, "providers": left}), permitted)


def save_choices(raw, permitted=without_a_question) -> None:
    raw = only_known_fields(raw, CHOICE_FIELDS, "the online model choices")
    with _lock:
        saved = read_saved()
        chosen = {**saved, **{name: value or "" for name, value in raw.items()}}
        checked = with_choices_that_exist(chosen)
        if any(checked[name] != chosen[name] for name in raw):
            raise OnlineModelError("auto_model and takeover_model must be the id of an online model you added, or null")
        write_if_permitted(saved, checked, permitted)
