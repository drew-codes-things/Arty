from dataclasses import dataclass

import engine_extras
import engine_pulls
import extra_runtimes

from engine_extras import OK, Trouble

SUGGEST_PATH, LAYOUT_PATH = "/api/suggest", "/api/gpu-layout"
SUGGEST_SECONDS, LAYOUT_SECONDS = 20, 8
NO_MODEL_TOOLS = 501
BYTES_PER_MIB = 1024 * 1024
MOST_MIB, MOST_WEIGHT = 10 ** 9, 10 ** 9
FITS, PARTLY, UNKNOWN_FIT = "fits", "partly", "unknown"
AUTO = "auto"

NO_SUGGESTION = "This engine can't suggest a model, so none can be downloaded here."
ONLY_LISTS = "This engine only lists its models. Download or remove them with the engine's own program."
NO_CARDS_TOLD = "This engine doesn't tell which graphics cards it has."
NAMELESS_CARD = "a graphics card without a name"
AUTOMATIC, CHOICE_NOT_TOLD = "chosen automatically", "not known"
CARD_NOT_THERE = "a card that isn't there now ({id})"


@dataclass(frozen=True)
class Offer:
    name: str
    source: str
    why: str
    bytes: int
    fits: str
    is_estimated: bool
    is_here: bool


@dataclass(frozen=True)
class Picks:
    offers: list[Offer]
    left_out: list[dict]
    suggested: str
    why: str


@dataclass(frozen=True)
class Layout:
    cards: list[dict]
    use: dict[str, dict]
    note: str


def usable_name(raw) -> str:
    return raw if engine_extras.model_names_in([raw]) == [raw] else ""


def entries_in(raw: dict, name: str) -> list[dict]:
    listed = raw.get(name, [])
    if not isinstance(listed, list):
        raise Trouble(503, engine_pulls.ANOTHER_PROGRAM)
    return [entry for entry in listed[:engine_extras.MOST_LISTED] if isinstance(entry, dict)]


def bytes_in(raw) -> int | None:
    size = engine_extras.number_in(raw, MOST_MIB, int)
    return None if size is None else size * BYTES_PER_MIB


def offer_in(entry: dict) -> Offer | None:
    is_here = entry.get("installed") is True
    name, source, fits = usable_name(entry.get("model")), usable_name(entry.get("pull")), entry.get("fits")
    if not name or not source and not is_here:
        return None
    return Offer(name, source, engine_extras.cleaned(entry.get("why")), bytes_in(entry.get("size_mb")) or 0,
                 fits if fits in (FITS, PARTLY) else UNKNOWN_FIT, entry.get("estimated") is True, is_here)


def picks() -> Picks:
    status, data = engine_extras.exchange(extra_runtimes.the_engine(), "POST", SUGGEST_SECONDS, {}, path=SUGGEST_PATH)
    if status == NO_MODEL_TOOLS:
        raise Trouble(NO_MODEL_TOOLS, ONLY_LISTS)
    if status in engine_extras.HAS_NO_LIST:
        raise Trouble(404, NO_SUGGESTION)
    if status != OK:
        raise engine_extras.refusal_of(status, data)
    raw = engine_extras.parsed(data)
    offers = [offer for entry in entries_in(raw, "models") if (offer := offer_in(entry))]
    left_out = [{"name": entry["model"], "why": engine_extras.cleaned(entry.get("why"))} for entry in entries_in(raw, "left_out")
                if usable_name(entry.get("model"))]
    suggested = raw.get("suggested")
    name = suggested.get("model") if isinstance(suggested, dict) else None
    if suggested is not None and not any(offer.name == name for offer in offers):
        raise Trouble(503, engine_pulls.ANOTHER_PROGRAM)
    return Picks(offers, left_out, name or "", engine_extras.cleaned(raw.get("why")))


def shown_card(entry: dict) -> dict:
    return {"id": engine_extras.cleaned(entry.get("id")), "name": engine_extras.cleaned(entry.get("name")) or NAMELESS_CARD,
            "bytes": bytes_in(entry.get("total_mb")), "free_bytes": bytes_in(entry.get("free_mb"))}


def card_words(card_id, cards: list[dict]) -> str:
    wanted = engine_extras.cleaned(card_id)
    if not wanted:
        return CHOICE_NOT_TOLD
    place = next((place for place, card in enumerate(cards, 1) if card["id"] == wanted), None)
    return f"Card {place}" if place else CARD_NOT_THERE.format(id=wanted)


def choice_words(choice, cards: list[dict]) -> str:
    if choice == AUTO:
        return AUTOMATIC
    if not isinstance(choice, list):
        return card_words(choice, cards)
    shares = [share if isinstance(share, dict) else {} for share in choice]
    weights = [engine_extras.number_in(share.get("weight"), MOST_WEIGHT, (int, float)) for share in shares]
    if not shares or not all(weights):
        return CHOICE_NOT_TOLD
    return "split over " + " and ".join(f"{card_words(share.get('id'), cards)} ({weight / sum(weights):.0%})"
                                        for share, weight in zip(shares, weights))


def layout() -> Layout:
    status, data = engine_extras.exchange(extra_runtimes.the_engine(), "GET", LAYOUT_SECONDS, path=LAYOUT_PATH)
    if status in engine_extras.HAS_NO_LIST:
        raise Trouble(404, NO_CARDS_TOLD)
    if status != OK:
        raise engine_extras.refusal_of(status, data)
    raw = engine_extras.parsed(data)
    if "cards" not in raw:
        raise Trouble(503, engine_pulls.ANOTHER_PROGRAM)
    cards = [shown_card(entry) for entry in entries_in(raw, "cards")]
    use = {entry["model"]: {"now": choice_words(entry.get("now"), cards), "suggested": choice_words(entry.get("gpu"), cards),
                            "why": engine_extras.cleaned(entry.get("why"))}
           for entry in entries_in(raw, "models") if usable_name(entry.get("model"))}
    return Layout(cards, use, engine_extras.cleaned(raw.get("note")))
