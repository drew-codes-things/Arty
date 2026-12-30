import hashlib
import sqlite3

import connections
import online_budget
import online_models
import settings_book
import settings_routes

from prompting import local_zone

ROUTE = ["v1", "online-models"]
NEEDS_MAIN_KEY = "only Arty's own key can see or change the online models"
NO_PROVIDER = "no such online model provider"
OWNER_KEY = "owner_key"
CONFIRMING_FIELDS = frozenset({"agreed", OWNER_KEY})
NO_MODEL = "that provider has no such model"
TRUST = "trust"
TRUST_FIELDS = frozenset({"model", "trusted", "agreed"})
AGREEMENT_CHARS = 16
NEEDS_APPROVAL = "needs_approval"
TRUST_NOTE = ("If you trust {label}, everything a reply of it needs goes to {provider} at {address}: this chat, my persona with what it "
              "says about you, your writing style, what an app tells me about you or how to answer, your memories and earlier conversations, "
              "files and pictures as text, your screen and what the tools find in your mail, calendar, files and computer. {provider} may keep it. It can use the same tools as the home model, and risky actions still ask you first.")
NOT_FOUND = 404, {"error": {"message": "not found"}}
PRICES_MISSING = ("monthly_cap is set but these models have no input_price and output_price, so they are never called "
                  "online: {models}")


class NeedsAgreement(Exception):
    def __init__(self, note: str, agreement: str):
        super().__init__(note)
        self.agreement = agreement


def refused(status: int, message: str) -> tuple[int, dict]:
    return status, {"error": {"message": message}}


def warnings_for(provider: dict) -> list[str]:
    if provider["monthly_cap"] is None:
        return []
    unpriced = [model["model"] for model in provider["models"] if model["input_price"] is None or model["output_price"] is None]
    return [PRICES_MISSING.format(models=", ".join(unpriced))] if unpriced else []


def spent(provider_id: str, zone) -> float | None:
    try:
        return online_budget.spent_this_month(provider_id, zone)
    except (sqlite3.Error, OSError):
        return None


def public_provider(provider_id: str, provider: dict, zone) -> dict:
    shown = {name: provider[name] for name in ("name", "address", "style", "monthly_cap", "timeout_seconds", "reply_limit_field")}
    listed = [{"id": choice.name, **model, "trusted": online_models.trust_of(choice) is not None}
              for choice, model in zip(online_models.choices_in({provider_id: provider}), provider["models"])]
    return {"id": provider_id, **shown, "models": listed, "has_key": bool(provider["key"]),
            "header_names": sorted(provider["headers"]), "month": online_budget.month_of(zone),
            "spent_this_month": spent(provider_id, zone), "warnings": warnings_for(provider)}


def listing() -> dict:
    saved, zone = online_models.read_saved(), local_zone(connections.load_config())
    return {"providers": [public_provider(provider_id, provider, zone) for provider_id, provider in online_models.usable_providers(saved).items()],
            "auto_model": saved.get("auto_model") or None, "takeover_model": saved.get("takeover_model") or None,
            "styles": list(online_models.STYLE_PATHS)}


def change_trust(provider_id: str, given: dict) -> None:
    body = {name: value for name, value in given.items() if name != OWNER_KEY}
    wanted = online_models.only_known_fields(body, TRUST_FIELDS, "the trust in a model")
    if not isinstance(wanted.get("trusted"), bool):
        raise online_models.OnlineModelError("trusted must be true or false")
    choice = online_models.find(online_models.full_name(provider_id, str(wanted.get("model") or "")))
    if choice is None:
        raise online_models.NoSuchProvider(NO_MODEL)
    note = TRUST_NOTE.format(label=choice.label, provider=choice.provider_name, address=choice.address)
    agreement = hashlib.sha256(f"{online_models.account_of(choice)}{note}".encode()).hexdigest()[:AGREEMENT_CHARS]
    if wanted["trusted"] and wanted.get("agreed") != agreement:
        raise NeedsAgreement(note, agreement)
    if wanted["trusted"]:
        settings_routes.require_typed_key(given, [])
    online_models.save_trust(choice, wanted["trusted"])


def permission_for(body: dict):
    permitted = settings_routes.permission_for(body)
    return lambda before, after: permitted(settings_book.asks_between(before, after))


def change(method: str, rest: list[str], request) -> bool:
    given = request or {}
    permitted = permission_for(given)
    body = {name: value for name, value in given.items() if name not in CONFIRMING_FIELDS}
    if method == "PUT" and not rest:
        online_models.save_choices(body, permitted)
    elif method == "PUT" and len(rest) == 1:
        online_models.save_provider(rest[0], body, permitted)
    elif method == "PUT" and len(rest) == 2 and rest[1] == TRUST:
        change_trust(rest[0], given)
    elif method == "DELETE" and len(rest) == 1:
        online_models.delete_provider(rest[0], permitted)
    else:
        return method == "GET" and not rest
    return True


def answer(method: str, rest: list[str], body, is_owner: bool) -> tuple[int, dict]:
    if not is_owner:
        return refused(403, NEEDS_MAIN_KEY)
    try:
        return (200, listing()) if change(method, rest, body) else NOT_FOUND
    except (settings_book.NeedsYes, settings_routes.NeedsKey) as asked:
        return settings_routes.asked_back(asked)
    except online_models.OnlineModelError as error:
        return refused(400, str(error))
    except NeedsAgreement as needed:
        return 409, {"error": {"message": str(needed), "type": NEEDS_APPROVAL, "agree": needed.agreement}}
    except online_models.NoSuchProvider:
        return refused(404, NO_PROVIDER)
    except online_models.UnreadableSettings as error:
        return refused(503, str(error))
