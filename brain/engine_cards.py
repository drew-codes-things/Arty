import json
import logging
import threading
from dataclasses import dataclass, field

import engine_advice
import engine_extras
import engine_pulls
import extra_runtimes
import settings_book
import settings_file
import settings_versions

from engine_advice import AUTO
from engine_extras import OK, Trouble

log = logging.getLogger("brain")

CARDS_PATH = "/api/model-cards"
LOOK_SECONDS, CHOOSE_SECONDS = 8, 15
FROM_FILE = "file"
IN_THE_FILE, IN_AN_APP, NOWHERE = "file", "app", "nothing"
GROUP, GROUP_LABEL, SETTING, SETTING_LABEL = "engine_cards", "Graphics cards", "engine_card", "Graphics card"

NO_ROUTE = "This engine takes no choice of graphics card from an app."
HOW_IN_THE_FILE = (f"{NO_ROUTE} So Arty shows the card and can't change it. On the engine's machine, put \"gpu\" with the id of a card under the "
                   "model's name in \"model_settings\" in engine.json and restart the engine. To go back to automatic, take \"gpu\" out again and "
                   "restart it.")
HOW_IN_AN_APP = ("A choice made in an app counts over the engine's own file, from the next time the model is loaded. Arty only shows a split over "
                 "several cards.")
NOT_POSSIBLE_NOW = "No graphics card can be chosen right now: {reason}"
NO_CARD = "The engine lists no graphics card, so there is none to choose."
ONE_CARD = "The engine lists one graphics card, so there is nothing to choose."
NO_IDS = "None of the graphics cards has an id, so none can be chosen."
SET_BY = {IN_AN_APP: "an app", IN_THE_FILE: "the engine's own file", NOWHERE: "nobody, so it is automatic"}
AUTOMATIC_WORDS, FILE_WORDS = "Automatic", "The engine's own file"

BAD_CARD = f"card must be {AUTO}, {FROM_FILE} or the id of a card"
MODEL_NOT_LISTED = "The engine doesn't list a graphics card for that model, so nothing was changed."
CARD_GONE = "That graphics card isn't there any more, so nothing was changed. Open this page again to see the cards."
SET_ALREADY = "The model is set to that already."
NOTHING_CHANGED = "Nothing was changed."
NOT_USED = "a choice the engine doesn't use, so {instead}"
NOT_KNOWN_WHETHER = "Arty can't tell whether the card was changed. Open this page again to see it."


@dataclass(frozen=True)
class Placed:
    gpu: object
    set_by: str
    in_file: object
    needed: int | None
    note: str = ""

    @property
    def chosen(self):
        return self.gpu if self.set_by == IN_AN_APP else FROM_FILE

    @property
    def has_an_unused_choice(self) -> bool:
        return self.set_by != IN_AN_APP and bool(self.note)

    @property
    def has_a_stored_choice(self) -> bool:
        return self.set_by == IN_AN_APP or self.has_an_unused_choice

    def holds(self, choice) -> bool:
        return self.chosen == choice and not self.has_an_unused_choice


@dataclass(frozen=True)
class Cards:
    layout: engine_advice.Layout
    placed: dict[str, Placed] = field(default_factory=dict)
    rooms: dict[str, int | None] = field(default_factory=dict)
    how: str = HOW_IN_THE_FILE

    @property
    def no_card_to_pick(self) -> str:
        if not self.layout.cards:
            return NO_CARD
        if len(self.layout.cards) == 1:
            return ONE_CARD
        return "" if self.how != HOW_IN_AN_APP or any(card["id"] for card in self.layout.cards) else NO_IDS

    @property
    def why_none(self) -> str:
        return "" if any(placed.has_a_stored_choice for placed in self.placed.values()) else self.no_card_to_pick

    def why_not_for(self, name: str, card: str) -> str:
        may_go_back = name in self.placed and self.placed[name].has_a_stored_choice and card in (AUTO, FROM_FILE)
        return ("" if may_go_back else self.no_card_to_pick) or (self.how if self.how != HOW_IN_AN_APP else "")


@dataclass(frozen=True)
class Change:
    model: str
    before: object
    after: object
    words: dict
    question: str = ""


change_lock = threading.Lock()


def usable_id(raw) -> str:
    return raw if isinstance(raw, str) and raw and engine_extras.cleaned(raw) == raw else ""


def choice_in(raw):
    if not isinstance(raw, list):
        return usable_id(raw) or None
    shares = [{"id": usable_id(share.get("id")), "weight": engine_extras.number_in(share.get("weight"), engine_advice.MOST_WEIGHT, (int, float))}
              for share in raw if isinstance(share, dict)]
    is_whole = 0 < len(raw) == len(shares) <= engine_extras.MOST_LISTED and all(share["id"] and share["weight"] for share in shares)
    return shares if is_whole else None


def placed_in(entry: dict) -> Placed | None:
    gpu, set_by = choice_in(entry.get("gpu")), entry.get("set_by")
    if gpu is None or not isinstance(set_by, str) or set_by not in SET_BY:
        return None
    return Placed(gpu, set_by, choice_in(entry.get("in_file")), engine_advice.bytes_in(entry.get("needed_mb")),
                  engine_extras.cleaned(entry.get("note")))


def choices_for(placed: Placed, cards: list[dict]) -> list[dict]:
    to_pick = [(card["id"], f"Card {place}: {card['name']}") for place, card in enumerate(cards, 1) if card["id"]] if len(cards) > 1 else []
    if not to_pick and not placed.has_a_stored_choice:
        return []
    is_automatic = placed.gpu == AUTO and not placed.has_an_unused_choice
    shown = [{"card": AUTO, "words": AUTOMATIC_WORDS, "is_now": is_automatic},
             *({"card": card, "words": words, "is_now": placed.gpu == card} for card, words in to_pick)]
    return [*shown, {"card": FROM_FILE, "words": FILE_WORDS, "is_now": False}] if placed.has_a_stored_choice else shown


def use_in(entry: dict, placed: Placed | None, cards: list[dict]) -> dict:
    now = engine_advice.choice_words(entry.get("gpu"), cards)
    suggested = entry.get("suggested") if isinstance(entry.get("suggested"), dict) else {}
    note, fits = engine_extras.cleaned(entry.get("note")), entry.get("fits")
    return {"now": now, "suggested": engine_advice.choice_words(suggested.get("gpu"), cards) if suggested else now,
            "why": engine_extras.cleaned(suggested.get("why")), "set_by": SET_BY[placed.set_by] if placed else engine_advice.CHOICE_NOT_TOLD,
            "note": note, "fits": fits if isinstance(fits, bool) else None, "fits_why": engine_extras.cleaned(entry.get("fits_why")),
            "waits": entry.get("waits_for_next_load") is True, "choices": choices_for(placed, cards) if placed else []}


def told() -> Cards:
    status, data = engine_extras.exchange(extra_runtimes.the_engine(), "GET", LOOK_SECONDS, path=CARDS_PATH)
    if status in engine_extras.HAS_NO_LIST:
        raise Trouble(404, NO_ROUTE)
    if status != OK:
        raise engine_extras.refusal_of(status, data)
    raw = engine_extras.parsed(data)
    if "cards" not in raw or "models" not in raw:
        raise Trouble(503, engine_pulls.ANOTHER_PROGRAM)
    listed = engine_advice.entries_in(raw, "cards")
    cards = [{**engine_advice.shown_card(entry), "id": usable_id(entry.get("id"))} for entry in listed]
    entries = {entry["model"]: entry for entry in engine_advice.entries_in(raw, "models") if engine_advice.usable_name(entry.get("model"))}
    placed = {name: found for name, entry in entries.items() if (found := placed_in(entry))}
    use = {name: use_in(entry, placed.get(name), cards) for name, entry in entries.items()}
    rooms = {card["id"]: engine_advice.bytes_in(entry.get("room_mb")) for card, entry in zip(cards, listed) if card["id"]}
    return Cards(engine_advice.Layout(cards, use, engine_extras.cleaned(raw.get("note"))), placed, rooms, HOW_IN_AN_APP)


def look() -> Cards:
    try:
        return told()
    except Trouble as trouble:
        reason = engine_pulls.in_our_words(trouble)
    how = HOW_IN_THE_FILE if reason.status == 404 else NOT_POSSIBLE_NOW.format(reason=reason)
    return Cards(engine_advice.layout(), how=how)


def words_of(choice, in_file, cards: list[dict]) -> str:
    if choice != FROM_FILE:
        return engine_advice.choice_words(choice, cards)
    there = engine_advice.choice_words(in_file, cards) if in_file else engine_advice.AUTOMATIC
    return f"the engine's own file ({there})"


def request_words(name: str, card: str, placed: Placed, cards: list[dict]) -> str:
    if card == AUTO:
        return f"Let the engine choose the graphics card for \"{name}\"?"
    if card == FROM_FILE:
        there = f"There it says: {engine_advice.choice_words(placed.in_file, cards)}." if placed.in_file else "It sets no card there, so it is automatic."
        return f"Go back to the engine's own file for the graphics card of \"{name}\"? {there}"
    card_name = next(entry["name"] for entry in cards if entry["id"] == card)
    return f"Use {engine_advice.card_words(card, cards)} ({card_name}) for \"{name}\"?"


def too_small_words(needed: int | None, room: int | None) -> str:
    if needed is None or room is None or needed <= room:
        return ""
    return f" It doesn't fit there: it needs {engine_pulls.size_words(needed)} and the card has room for {engine_pulls.size_words(room)}."


def change_to(found: Cards, name: str, after, question: str = "") -> Change:
    placed, cards = found.placed[name], found.layout.cards
    before = words_of(placed.chosen, placed.in_file, cards)
    words = {"before": NOT_USED.format(instead=before) if placed.has_an_unused_choice else before, "after": words_of(after, placed.in_file, cards)}
    return Change(name, placed.chosen, after, words, question)


def planned(name: str, card) -> Change:
    if not usable_id(card):
        raise Trouble(400, BAD_CARD)
    found = look()
    if reason := found.why_not_for(name, card):
        raise Trouble(409, reason)
    if name not in found.placed:
        raise Trouble(404, MODEL_NOT_LISTED)
    placed, cards = found.placed[name], found.layout.cards
    if card not in (AUTO, FROM_FILE) and card not in found.rooms:
        raise Trouble(409, CARD_GONE)
    offered = {choice["card"]: choice["is_now"] for choice in found.layout.use[name]["choices"]}
    if offered.get(card, True):
        raise Trouble(409, SET_ALREADY)
    question = (f"{request_words(name, card, placed, cards)}{too_small_words(placed.needed, found.rooms.get(card))} Now: "
                f"{engine_advice.choice_words(placed.gpu, cards)}, set by {SET_BY[placed.set_by]}. It counts from the next time the model is loaded.")
    return change_to(found, name, card, question)


def placed_now(name: str) -> Placed | None:
    try:
        return told().placed.get(name)
    except Trouble:
        return None


def is_set_now(change: Change) -> bool:
    placed = placed_now(change.model)
    return placed is not None and placed.holds(change.after)


def note_of_the_change(change: Change, answer: dict) -> str:
    is_its_state = answer.get("model") == change.model and "error" not in answer
    placed = (placed_in(answer) if is_its_state else None) or placed_now(change.model)
    note = engine_extras.cleaned(answer.get("note"))
    if placed and placed.holds(change.after):
        return note
    error = engine_extras.cleaned(answer.get("error"))
    reason = engine_extras.in_its_words(error or note) if error or note else ""
    is_as_before = placed is not None and placed.holds(change.before)
    raise Trouble(409 if is_as_before else 503, " ".join(filter(None, (NOTHING_CHANGED if is_as_before else NOT_KNOWN_WHETHER, reason))))


def send(change: Change) -> str:
    try:
        status, data = engine_extras.exchange(extra_runtimes.the_engine(), "POST", CHOOSE_SECONDS, {"model": change.model, "gpu": change.after},
                                              path=CARDS_PATH)
        if 400 <= status < 500:
            raise Trouble(409, f"{NOTHING_CHANGED} {engine_extras.refusal_of(status, data)}")
        if status != OK:
            raise Trouble(503, str(engine_extras.refusal_of(status, data)))
        answer = engine_extras.parsed(data)
    except Trouble as trouble:
        if trouble.status == 409:
            raise
        if is_set_now(change):
            return ""
        raise Trouble(503, f"{engine_pulls.in_our_words(trouble)} {NOT_KNOWN_WHETHER}") from None
    return note_of_the_change(change, answer)


def recorded(change: Change, who: str, source: str, undone: int | None) -> str:
    line = {"setting": SETTING, "item": change.model, "before": change.before, "after": change.after, "words": change.words}
    try:
        with settings_file.lock:
            settings_versions.write(settings_versions.noted(settings_versions.book(), GROUP, {}, [line], who, source, undone))
    except OSError as error:
        log.error("the card of %s was changed, but its history wasn't: %s", change.model, error)
        return settings_book.HISTORY_NOT_WRITTEN
    log.info("engine cards: %s changed the card of %s", who, change.model)
    return ""


def carried_out(change: Change, who: str, source: str = settings_versions.APP, undone: int | None = None) -> str:
    settings_versions.book()
    note = send(change)
    warning = recorded(change, who, source, undone)
    return " ".join(filter(None, (engine_extras.in_its_words(note) if note else "", warning)))


def shown_version(version: dict) -> dict:
    lines = [{"setting": SETTING, "label": SETTING_LABEL, "item": change["item"], **change["words"]} for change in version["changes"]]
    return {**version, "changes": lines, "group_label": GROUP_LABEL}


def undo_plan(version: dict) -> tuple[Change, str]:
    change = version["changes"][0]
    found = told()
    if change["item"] not in found.placed:
        raise Trouble(404, MODEL_NOT_LISTED)
    placed = found.placed[change["item"]]
    if placed.holds(change["before"]):
        raise settings_book.Refused({"version": settings_book.NOTHING_TO_UNDO})
    return change_to(found, change["item"], change["before"]), json.dumps([placed.chosen, placed.in_file, placed.has_an_unused_choice])


def look_at_undo(version: dict) -> dict:
    change, revision = undo_plan(version)
    line = {"setting": SETTING, "label": SETTING_LABEL, "item": change.model, **change.words}
    return {"ok": True, "changes": [line], "asks": [], "needs_key": False, "group": GROUP, "revision": revision}


def undo(version: dict, revision, who: str) -> dict:
    with change_lock:
        change, now = undo_plan(version)
        if revision != now:
            raise settings_book.ChangedElsewhere
        warning = carried_out(change, who, settings_versions.UNDO, version["id"])
    return {"group": GROUP, "label": GROUP_LABEL, "revision": "", "settings": [], "saved": True, "warning": warning}
