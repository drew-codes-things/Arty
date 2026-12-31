import dataclasses
import functools
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse

import crisis_meaning
import engine_advice
import engine_cards
import engine_extras
import engine_pulls
import extra_runtimes
import models
import online_models
import settings_book
import settings_catalogue as catalogue
import settings_file
import settings_routes
import setup_state

from engine_advice import usable_name
from engine_extras import OK, Trouble

ROUTE = ["v1", "engine", "models"]
PROGRESS = ["download"]
DOWNLOAD, CANCEL, REMOVE, CHOOSE_CARD = "download", "cancel", "remove", "choose_card"
DELETE_PATH, NAMED_MODEL_PATH = "/api/delete", "/v1/models/"
DELETE_SECONDS, NAMED_MODEL_SECONDS = 60, 5
QUESTION_SECONDS, MOST_QUESTIONS = 15 * 60, 8
ROLES = ("model", "coding_model", "vision_model", "audio_model", "helper_models", "request_router.small_model", "request_router.big_model",
         "request_router.router_model", "split_reader.model", "understanding_pass.model")
LISTS = ("arty_models", "solo_models", "manual_rpc_models")
NO_JOBS = frozenset({*LISTS, "unrestricted_models", "model_labels", "model_aliases", "model_strengths", "tool_groups"})
NAMES_MODELS = re.compile(r"(?:.*_)?models?|roles")
PATTERN_MARK = "*"
LOOKER_SETTING, USUAL_LOOKER = "VISION_MODEL", "bonsai2.5-27b-ptq1:latest"
LOOKER_ROLE = "Looking at Arty's own desktop"
MEANING_ROLE = "Noticing when someone may be in danger, and searching documents"
LOADED_NOW = "it is loaded right now"

NEEDS_MAIN_KEY = "only Arty's own key can see, download or remove the engine's models"
BAD_ACTION = "action must be download, cancel, remove or choose_card"
BAD_MODEL = "model must be the name of a model"
NO_SUCH_MODEL = "That model isn't on the engine any more."
NOT_OFFERED = "The engine doesn't offer that model for download."
NOT_KNOWN_WHETHER_LOADED = "The engine doesn't say which models are loaded right now, so Arty can't tell which are in use."
NOT_KNOWN_WHICH = ("Arty couldn't ask the engine which model \"{name}\" is, which has a job here ({label}). It may be this one, so nothing was "
                   "removed. Try again in a moment.")
NOTHING_SUGGESTED = "The engine suggests no model for this machine."
SUGGESTED_IS_HERE = "The engine suggests {name}, which is here already."
HERE_ALREADY = "It is here already."
SIZE_NOT_KNOWN = "The engine can't tell its size, so Arty can't check whether it fits and doesn't download it."
CARDS_NOT_SHOWN = "Showing the graphics cards: {reason}"
ROOM_NOT_SEEN = "Seeing how much room the engine's disk has: Arty has no view of that disk."


class NeedsYes(Exception):
    def __init__(self, message: str, agree: str):
        super().__init__(message)
        self.agree = agree


class Questions:
    def __init__(self):
        self.lock = threading.Lock()
        self.open: dict[str, tuple] = {}

    def ask(self, subject: tuple) -> str:
        token = secrets.token_urlsafe()
        with self.lock:
            self.open[token] = subject, time.monotonic()
            while len(self.open) > MOST_QUESTIONS:
                self.open.pop(next(iter(self.open)))
        return token

    def is_answered(self, token, subject: tuple) -> bool:
        with self.lock:
            asked, moment = self.open.pop(token, (None, 0.0)) if isinstance(token, str) else (None, 0.0)
        return asked == subject and time.monotonic() - moment <= QUESTION_SECONDS


downloads = engine_pulls.Downloads()
questions = Questions()
settings_routes.version_keepers[engine_cards.GROUP] = engine_cards


def on_the_engine() -> list[dict]:
    try:
        return [model for model in models.engine_models(refresh=True) if not models.is_remote(model["name"])]
    except OSError:
        raise Trouble(503, engine_pulls.NOT_ANSWERING) from None
    except ValueError:
        raise Trouble(503, engine_pulls.ANOTHER_PROGRAM) from None


def loaded_now() -> list[dict]:
    try:
        return models.loaded()
    except (urllib.error.URLError, OSError, ValueError):
        raise Trouble(503, NOT_KNOWN_WHETHER_LOADED) from None


def value_at(config: dict, path: str):
    for name in path.split("."):
        config = config.get(name) if isinstance(config, dict) else None
    return config


def role_label(path: str) -> str:
    if path in catalogue.SETTINGS:
        return catalogue.SETTINGS[path].label
    return catalogue.FILE_ONLY.get(path) or catalogue.FILE_ONLY.get(path.partition(".")[0]) or path


def names_at(config: dict, paths: tuple) -> list[tuple[str, str]]:
    found = []
    for path in paths:
        value = value_at(config, path)
        found += [(role_label(path), name) for name in (value if isinstance(value, list) else [value]) if isinstance(name, str) and name]
    return found


def texts_under(value, path: tuple = ()) -> list[tuple[tuple, str]]:
    if isinstance(value, dict):
        return [found for name, inside in value.items() for found in texts_under(inside, (*path, name))]
    if isinstance(value, list):
        return [found for inside in value for found in texts_under(inside, path)]
    return [(path, value)] if isinstance(value, str) and value else []


def names_elsewhere(config: dict, found: list[dict]) -> list[tuple[str, str]]:
    return [(role_label(".".join(path)), text) for path, text in texts_under(config)
            if path[0] not in NO_JOBS and ".".join(path) not in ROLES and PATTERN_MARK not in text
            and (any(map(NAMES_MODELS.fullmatch, path)) or listed_name(text, found))]


def names_of_the_looker() -> list[tuple[str, str]]:
    has_no_desktop = setup_state.is_done()
    name = os.environ.get(LOOKER_SETTING) or ("" if has_no_desktop else USUAL_LOOKER)
    return [(LOOKER_ROLE, name)] if name else []


def names_by_role(config: dict, found: list[dict]) -> list[tuple[str, str]]:
    return [(MEANING_ROLE, crisis_meaning.MEANING_MODEL), *names_of_the_looker(), *names_at(config, ROLES), *names_elsewhere(config, found)]


def by_model(named: list[tuple[str, str]], model_name_of) -> dict[str, list[str]]:
    labels: dict[str, list[str]] = {}
    for label, name in named:
        if model_name := model_name_of(label, name):
            labels.setdefault(model_name, []).append(label)
    return labels


def name_as_far_as_known(_label: str, name: str) -> str:
    model = models.find(name)
    return model["name"] if model else ""


def listed_name(name: str, found: list[dict]) -> str:
    return next((model["name"] for model in found if model["name"] in (name, f"{name}:latest")), "")


def name_for_certain(label: str, name: str, found: list[dict]) -> str:
    listed = listed_name(name, found)
    if listed or models.is_remote(name) or online_models.entry(name):
        return listed
    path = f"{NAMED_MODEL_PATH}{urllib.parse.quote(name, safe='/:')}"
    try:
        status, data = engine_extras.exchange(extra_runtimes.the_engine(), "GET", NAMED_MODEL_SECONDS, path=path)
        if status == engine_extras.NOT_FOUND:
            return ""
        served = usable_name(engine_extras.parsed(data).get("id")) if status == OK else ""
    except Trouble:
        served = ""
    if not (listed := listed_name(served, found)):
        raise Trouble(503, NOT_KNOWN_WHICH.format(name=name, label=label))
    return listed


def use_of(name: str, roles: dict[str, list[str]], running: list[dict]) -> str:
    if name in roles:
        return ", ".join(roles[name])
    is_running = models.is_among(name, running) or models.is_manual_rpc_model(name) and models.manual_rpc_in_use()
    return LOADED_NOW if is_running else ""


def fits_the_card(model: dict, budget: int) -> bool | None:
    return model["bytes"] * models.LOAD_OVERHEAD <= budget if model["bytes"] else None


def shown_model(model: dict, roles: dict, running: list[dict], budget: int, card_use: dict) -> dict:
    return {"name": model["name"], "label": models.display_name(model["name"]), "bytes": model["bytes"], "fits": fits_the_card(model, budget),
            "in_use": use_of(model["name"], roles, running), "card": card_use.get(model["name"])}


def offers_for(found: list[dict]) -> engine_advice.Picks:
    picks = engine_advice.picks()
    offers = [dataclasses.replace(offer, is_here=offer.is_here or models.is_among(offer.name, found)) for offer in picks.offers]
    return dataclasses.replace(picks, offers=offers)


def may_be_partly_here(name: str) -> bool:
    last = downloads.shown()["last_download"]
    return bool(last) and not last["ok"] and last["name"] == name


def why_not_downloaded(offer: engine_advice.Offer, free: int | None) -> str:
    if offer.is_here:
        return HERE_ALREADY
    if not offer.bytes or offer.fits == engine_advice.UNKNOWN_FIT:
        return SIZE_NOT_KNOWN
    needed = 0 if may_be_partly_here(offer.name) else offer.bytes
    is_too_large = free is not None and needed + engine_pulls.LEFT_FREE_BYTES > free
    return engine_pulls.no_room_words(needed, free) if is_too_large else ""


def shown_offer(offer: engine_advice.Offer, free: int | None) -> dict:
    return {"name": offer.name, "why": offer.why, "bytes": offer.bytes, "is_estimated": offer.is_estimated, "fits": offer.fits,
            "why_not": why_not_downloaded(offer, free)}


def note_about(picks: engine_advice.Picks) -> str:
    if not picks.suggested:
        return f"{NOTHING_SUGGESTED} {engine_extras.in_its_words(picks.why)}"
    is_here = any(offer.is_here for offer in picks.offers if offer.name == picks.suggested)
    return SUGGESTED_IS_HERE.format(name=picks.suggested) if is_here else ""


def shown_offers(found: list[dict], free: int | None) -> dict:
    try:
        picks = offers_for(found)
    except Trouble as trouble:
        return {"offers": [], "left_out": [], "offer_note": str(engine_pulls.in_our_words(trouble)),
                "only_lists": trouble.status == engine_advice.NO_MODEL_TOOLS}
    return {"offers": [shown_offer(offer, free) for offer in picks.offers], "left_out": picks.left_out, "offer_note": note_about(picks),
            "only_lists": False}


def shown_cards(found: engine_cards.Cards) -> dict:
    cards, note = found.layout.cards, found.layout.note
    has_several = len(cards) > 1
    is_told_by_the_note = bool(note) and found.how == engine_cards.HOW_IN_THE_FILE
    return {"cards": cards, "cards_note": engine_extras.in_its_words(note) if has_several and note else "",
            "cards_how": found.how if has_several and not is_told_by_the_note and not found.why_none else "", "no_card_choice": found.why_none}


def cards_or_reason() -> tuple[dict, dict, str]:
    try:
        found = engine_cards.look()
    except Trouble as trouble:
        none_told = {"cards": [], "cards_note": "", "cards_how": "", "no_card_choice": ""}
        return none_told, {}, CARDS_NOT_SHOWN.format(reason=engine_pulls.in_our_words(trouble))
    return shown_cards(found), found.layout.use, ""


def shown_downloads(found: list[dict]) -> dict:
    shown = downloads.shown()
    last = shown["last_download"]
    is_settled = bool(last) and not last["ok"] and models.is_among(last["name"], found)
    return {**shown, "last_download": None if is_settled else last}


def engine_free_bytes() -> int | None:
    return engine_pulls.free_bytes(extra_runtimes.the_engine().address)


def listing() -> dict:
    found, running = on_the_engine(), loaded_now()
    config, free = settings_file.read(models.CONFIG_FILE), engine_free_bytes()
    roles, budget = by_model(names_by_role(config, found), name_as_far_as_known), models.vram_budget(config)
    cards, card_use, no_cards = cards_or_reason()
    reason = settings_routes.why_not()
    return {"can_change": not reason, "why_not": reason, "card_bytes": budget, "free_bytes": free,
            "models": [shown_model(model, roles, running, budget, card_use) for model in found], **shown_offers(found, free),
            **cards, **shown_downloads(found), "limits": [*([no_cards] if no_cards else []), *([ROOM_NOT_SEEN] if free is None else [])]}


def download_question(offer: engine_advice.Offer, free: int | None) -> str:
    size = f"{'about ' if offer.is_estimated else ''}{engine_pulls.size_words(offer.bytes)}"
    room = (f"{engine_pulls.size_words(free)} is free on its disk, and Arty stops the download if it turns out too large for that."
            if free is not None else "Arty can't see how much room its disk has, so check that first.")
    rest = " Part of it may be there already." if may_be_partly_here(offer.name) else ""
    return f"Download \"{offer.name}\"? {engine_extras.in_its_words(offer.why)} It needs {size}.{rest} {room}"


def download(name: str, agreed) -> dict:
    downloads.refuse_a_second()
    if models.is_downloading():
        raise Trouble(409, engine_pulls.STILL_DOWNLOADING)
    picks, free = offers_for(on_the_engine()), engine_free_bytes()
    offer = next((offer for offer in picks.offers if offer.name == name), None)
    if offer is None:
        raise Trouble(404, NOT_OFFERED)
    if reason := why_not_downloaded(offer, free):
        raise Trouble(409, reason)
    subject = (DOWNLOAD, name, offer.source, offer.bytes)
    if not questions.is_answered(agreed, subject):
        raise NeedsYes(download_question(offer, free), questions.ask(subject))
    downloads.start(name, engine_pulls.Pull(extra_runtimes.the_engine(), offer.source, free), on_the_engine)
    return {"done": True}


def remove_question(model: dict, lists: list[str]) -> str:
    size = engine_pulls.size_words(model["bytes"]) if model["bytes"] else "size not known"
    named = " and ".join(f'"{label}"' for label in lists)
    warning = f" It is still named under {named}, so take it out there too." if lists else ""
    return f"Remove \"{model['name']}\" ({size}) from the engine's disk? To use it again it has to be downloaded again.{warning}"


def refuse_one_in_use(name: str, config: dict, found: list[dict], model_name_of) -> None:
    use = use_of(name, by_model(names_by_role(config, found), model_name_of), loaded_now())
    if use:
        raise Trouble(409, f"{name} is in use, so it can't be removed: {use}.")


def remove(name: str, agreed) -> dict:
    found = on_the_engine()
    model = next((model for model in found if model["name"] == name), None)
    if model is None:
        raise Trouble(404, NO_SUCH_MODEL)
    config, model_name_of = settings_file.read(models.CONFIG_FILE), functools.partial(name_for_certain, found=found)
    refuse_one_in_use(name, config, found, model_name_of)
    lists = by_model(names_at(config, LISTS), model_name_of).get(name, [])
    subject = (REMOVE, name, model["bytes"], model.get("digest"), tuple(lists))
    if not questions.is_answered(agreed, subject):
        raise NeedsYes(remove_question(model, lists), questions.ask(subject))
    status, data = engine_extras.exchange(extra_runtimes.the_engine(), "DELETE", DELETE_SECONDS, {"model": name}, path=DELETE_PATH)
    if status != OK:
        raise engine_extras.refusal_of(status, data)
    on_the_engine()
    return {"done": True}


def choose_card(name: str, body: dict, who: str) -> dict:
    with engine_cards.change_lock:
        change = engine_cards.planned(name, body.get("card"))
        subject = (CHOOSE_CARD, name, change.after, change.question)
        if not questions.is_answered(body.get("agreed"), subject):
            raise NeedsYes(change.question, questions.ask(subject))
        return {"done": True, "warning": engine_cards.carried_out(change, who)}


def changed(body: dict, label) -> dict:
    action, name = body.get("action"), body.get("model")
    if action not in (DOWNLOAD, CANCEL, REMOVE, CHOOSE_CARD):
        raise Trouble(400, BAD_ACTION)
    if not usable_name(name):
        raise Trouble(400, BAD_MODEL)
    if action == CANCEL:
        downloads.cancel(name)
        return {"done": True}
    if reason := settings_routes.why_not():
        raise Trouble(403, reason)
    if action == CHOOSE_CARD:
        return choose_card(name, body, label(body))
    return (download if action == DOWNLOAD else remove)(name, body.get("agreed"))


def answer(method: str, rest: list[str], body: dict | None, label) -> tuple[int, dict]:
    try:
        if method == "GET" and rest in ([], PROGRESS):
            return 200, downloads.shown() if rest else listing()
        return (200, changed(body or {}, label)) if method == "POST" and not rest else settings_routes.NOT_FOUND
    except NeedsYes as asked:
        return 409, {"error": {"message": str(asked), "type": "needs_approval", "agree": asked.agree}}
    except Trouble as trouble:
        ours = engine_pulls.in_our_words(trouble)
        return ours.status, {"error": {"message": str(ours)}}
    except settings_book.EDITABLE_FAILURES as error:
        return 503, {"error": {"message": str(error)}}
