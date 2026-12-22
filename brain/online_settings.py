import sqlite3

import connections
import online_budget
import online_models

from prompting import local_zone

ROUTE = ["v1", "online-models"]
NEEDS_MAIN_KEY = "only Arty's own key can see or change the online models"
NO_PROVIDER = "no such online model provider"
NOT_FOUND = 404, {"error": {"message": "not found"}}
PRICES_MISSING = ("monthly_cap is set but these models have no input_price and output_price, so they are never called "
                  "online: {models}")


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
    listed = [{"id": online_models.full_name(provider_id, model["model"]), **model} for model in provider["models"]]
    return {"id": provider_id, **shown, "models": listed, "has_key": bool(provider["key"]),
            "header_names": sorted(provider["headers"]), "month": online_budget.month_of(zone),
            "spent_this_month": spent(provider_id, zone), "warnings": warnings_for(provider)}


def listing() -> dict:
    saved, zone = online_models.read_saved(), local_zone(connections.load_config())
    return {"providers": [public_provider(provider_id, provider, zone) for provider_id, provider in online_models.usable_providers(saved).items()],
            "auto_model": saved.get("auto_model") or None, "takeover_model": saved.get("takeover_model") or None,
            "styles": list(online_models.STYLE_PATHS)}


def change(method: str, rest: list[str], body) -> bool:
    if method == "PUT" and not rest:
        online_models.save_choices(body)
    elif method == "PUT" and len(rest) == 1:
        online_models.save_provider(rest[0], body)
    elif method == "DELETE" and len(rest) == 1:
        online_models.delete_provider(rest[0])
    else:
        return method == "GET" and not rest
    return True


def answer(method: str, rest: list[str], body, is_owner: bool) -> tuple[int, dict]:
    if not is_owner:
        return refused(403, NEEDS_MAIN_KEY)
    try:
        return (200, listing()) if change(method, rest, body) else NOT_FOUND
    except online_models.OnlineModelError as error:
        return refused(400, str(error))
    except online_models.NoSuchProvider:
        return refused(404, NO_PROVIDER)
    except online_models.UnreadableSettings as error:
        return refused(503, str(error))
