import re
import urllib.error
from dataclasses import dataclass, field

import connections
import content_rules
import home_assistant
import models
import online_models
import remote_tools
import routing_rules

ENGINE_DOWN = "Arty's engine isn't answering, so this model can't be checked. Try again in a minute."
NOT_ON_THE_ENGINE = "{name} isn't on Arty's engine. Download it first."
NOT_A_CHAT_MODEL = "{name} only turns text into numbers, so it can't chat."
NO_TOOLS = "{name} can't use tools, so Arty would lose its memory saving, computer and browser."
LEAVES_HOME = "{name} runs on someone else's server, so it can't be used here."
NOT_A_LIST = "This must be a list."
ALWAYS_STAYS = "{names} can't be taken off: this is part of Arty's fixed safety rules."
NOT_A_TOOL = "{name} isn't the name of a tool, such as workspace__gmail_send."
UNKNOWN_TOOL = "Arty has no tool called {name}."
NOT_A_SITE = "{name} isn't a website name, such as example.com."
NOT_ONE_WORD = "{name} must be one word in small letters."
TOO_WIDE = "{name} is too short: use at least 3 letters, so it can't match everything."
MOVED_AWAY = "This address is another server, and a saved {lost} never goes to another server. Type the {lost} for this one."
MOST_ENTRIES = 200
MOST_NAME_CHARS = 200
FEWEST_PATTERN_LETTERS = 3
MOST_RULE_CHARS = 200
HUB_TOOL = re.compile(r"[a-z0-9_-]+__[a-zA-Z0-9_-]+")
TOOL_PATTERN = re.compile(r"[a-zA-Z0-9_*-]{1,100}")
MODEL_PATTERN = re.compile(r"[a-z0-9._*:-]{1,100}")
SITE = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z0-9-]{2,}")
ONE_WORD = re.compile(r"[a-z]{2,30}")
SAMPLING_LIMITS = {"temperature": (0, 2), "top_k": (0, 1000), "top_p": (0, 1), "min_p": (0, 1), "presence_penalty": (-2, 2)}
WHOLE_SAMPLING = frozenset({"top_k"})
NOT_THINKING = models.PLAIN_REPLY_SAMPLING


class NotAllowed(ValueError):
    pass


@dataclass
class Around:
    config: dict
    saved_providers: dict = field(default_factory=dict)
    private: dict = field(default_factory=dict)


def switch(value, _around: Around) -> bool:
    if not isinstance(value, bool):
        raise NotAllowed("This must be on or off.")
    return value


def only_on(refusal: str):
    def cleaned(value, around: Around) -> bool:
        if not switch(value, around):
            raise NotAllowed(refusal)
        return value
    return cleaned


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def number(lowest, highest, is_whole=True):
    kind = "a whole number" if is_whole else "a number"

    def cleaned(value, _around: Around):
        if not is_number(value) or not lowest <= value <= highest or is_whole and value != int(value):
            raise NotAllowed(f"This must be {kind} from {lowest} to {highest}.")
        return int(value) if is_whole else value
    return cleaned


def words(value, most: int, what: str) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text or len(text) > most or not text.isprintable():
        raise NotAllowed(f"{what} must be 1 to {most} characters on one line.")
    return text


def label(value, _around: Around, item: str) -> str:
    words(item, MOST_NAME_CHARS, "The model")
    return words(value, online_models.MOST_LABEL_CHARS, "The name")


def on_the_engine(value) -> dict:
    name = words(value, MOST_NAME_CHARS, "The model")
    if models.is_remote(name):
        raise NotAllowed(LEAVES_HOME.format(name=name))
    try:
        found = models.find(name)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise NotAllowed(ENGINE_DOWN) from None
    if found is None:
        raise NotAllowed(NOT_ON_THE_ENGINE.format(name=name))
    return found


def chat_model(value, around: Around) -> str:
    found = on_the_engine(value)
    if found.get("embedding"):
        raise NotAllowed(NOT_A_CHAT_MODEL.format(name=found["name"]))
    if not found.get("tools") and around.config.get("allow_toolless_models") is not True:
        raise NotAllowed(NO_TOOLS.format(name=found["name"]))
    return found["name"]


def any_model(value, _around: Around) -> str:
    return on_the_engine(value)["name"]


def model_or_none(ability: str = "", refusal: str = ""):
    def cleaned(value, _around: Around) -> str:
        if value == "":
            return value
        found = on_the_engine(value)
        if ability and not found.get(ability):
            raise NotAllowed(refusal.format(name=found["name"]))
        return found["name"]
    return cleaned


def window(value, _around: Around, item: str) -> int:
    trained = on_the_engine(item).get("context_length") or HIGHEST_WINDOW
    return number(LOWEST_WINDOW, min(trained, HIGHEST_WINDOW))(value, _around)


LOWEST_WINDOW, HIGHEST_WINDOW = 2048, 262144


def sampling(value, around: Around, item: str) -> dict:
    if item != models.DEFAULT_SAMPLING:
        on_the_engine(item)
    return sampling_fields(value, around, frozenset({NOT_THINKING}))


def sampling_fields(value, around: Around, nested: frozenset) -> dict:
    if not isinstance(value, dict) or not value:
        raise NotAllowed("Fill in at least one of these numbers.")
    if unknown := sorted(str(name) for name in value if name not in SAMPLING_LIMITS and name not in nested):
        raise NotAllowed(f"Arty doesn't know {', '.join(unknown)[:MOST_NAME_CHARS]}.")
    return {name: sampling_fields(given, around, frozenset()) if name in nested else sampling_number(name, given, around)
            for name, given in value.items()}


def sampling_number(name: str, given, around: Around):
    try:
        return number(*SAMPLING_LIMITS[name], is_whole=name in WHOLE_SAMPLING)(given, around)
    except NotAllowed as refusal:
        raise NotAllowed(f"{name}: {refusal}") from None


def entries(clean_entry, most: int = MOST_ENTRIES, fixed: tuple = ()):
    def cleaned(value, around: Around, before: list) -> list:
        if not isinstance(value, list):
            raise NotAllowed(NOT_A_LIST)
        if len(value) > most:
            raise NotAllowed(f"This can hold at most {most} entries.")
        if gone := [entry for entry in fixed if entry in before and entry not in value]:
            raise NotAllowed(ALWAYS_STAYS.format(names=", ".join(gone)))
        return list(dict.fromkeys(entry if is_kept(entry, before) else clean_entry(entry, around) for entry in value))
    return cleaned


def is_kept(entry, before: list) -> bool:
    return isinstance(entry, str) and entry in before


def shaped(value, pattern: re.Pattern, refusal: str) -> str:
    text = words(value, MOST_NAME_CHARS, "Each entry")
    if not pattern.fullmatch(text):
        raise NotAllowed(refusal.format(name=text))
    return text


def hub_tool(value, _around: Around) -> str:
    name = shaped(value, HUB_TOOL, NOT_A_TOOL)
    if connections.hub.routes and name not in connections.hub.routes:
        raise NotAllowed(UNKNOWN_TOOL.format(name=name))
    return name


def wide_enough(text: str) -> str:
    if sum(letter.isalnum() for letter in text) < FEWEST_PATTERN_LETTERS:
        raise NotAllowed(TOO_WIDE.format(name=text))
    return text


def tool_pattern(value, _around: Around) -> str:
    return wide_enough(shaped(value, TOOL_PATTERN, NOT_A_TOOL))


def model_pattern(value, _around: Around) -> str:
    return wide_enough(shaped(value.lower() if isinstance(value, str) else value, MODEL_PATTERN,
                              "{name} isn't a model name or a pattern such as *-abl."))


def site(value, _around: Around) -> str:
    text = value.strip().lower() if isinstance(value, str) else value
    return shaped(text, SITE, NOT_A_SITE)


def one_word(value, _around: Around) -> str:
    text = value.strip().lower() if isinstance(value, str) else value
    return shaped(text, ONE_WORD, NOT_ONE_WORD)


def remote_tool(value, _around: Around) -> str:
    if value not in remote_tools.ALLOWED:
        raise NotAllowed("Models on other servers can only have the tools on Arty's own short list.")
    return value


def routing_rule(value, _around: Around) -> str:
    return words(value, MOST_RULE_CHARS, "Each rule")


def reading_of(rule: str) -> str:
    return routing_rules.read([rule])[0].reading


def provider(value, around: Around, item: str) -> dict:
    if not online_models.PROVIDER_ID.fullmatch(item):
        raise NotAllowed("The short name must be 1 to 32 small letters, digits or -.")
    sent = as_typed(value) if isinstance(value, dict) else value
    earlier = around.saved_providers.get(item)
    try:
        cleaned = online_models.cleaned_provider(sent, earlier)
    except online_models.OnlineModelError as error:
        raise NotAllowed(f"{str(error)[:1].upper()}{str(error)[1:]}.") from None
    if lost := lost_secrets(sent, earlier, cleaned):
        raise NotAllowed(MOVED_AWAY.format(lost=" and ".join(lost)))
    return cleaned


def as_typed(shown: dict) -> dict:
    sent = {name: given for name, given in shown.items() if name not in SHOWN_ONLY}
    if isinstance(sent.get("models"), list):
        sent["models"] = [{**model, "label": model.get("label") or None} if isinstance(model, dict) else model for model in sent["models"]]
    return sent


def lost_secrets(sent: dict, earlier: dict | None, cleaned: dict) -> list[str]:
    named = {"key": "key", "headers": "extra headers"}
    return [name for part, name in named.items() if earlier and earlier[part] and part not in sent and not cleaned[part]]


SHOWN_ONLY = frozenset({"has_key", "header_names"})


def online_choice(value, around: Around) -> str:
    known = {online_models.full_name(provider_id, model["model"])
             for provider_id, kept in {**around.saved_providers, **around.private}.items() if kept for model in kept["models"]}
    if value != "" and (not isinstance(value, str) or value not in known):
        raise NotAllowed("Pick a model of one of your connections.")
    return value


def home_tick(value, _around: Around, item: str) -> str:
    if not home_assistant.is_device_id(item):
        raise NotAllowed("That isn't the id of a device, such as light.kitchen.")
    if value not in home_assistant.TICKS:
        raise NotAllowed("Arty doesn't know this kind of tick.")
    return value


def is_without_safety_rules(config: dict, name) -> bool:
    return isinstance(name, str) and bool(name) and content_rules.is_unrestricted(config, name)
