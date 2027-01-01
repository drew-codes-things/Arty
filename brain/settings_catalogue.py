import os
from collections.abc import Callable
from dataclasses import dataclass, field

import browser_sight
import content_rules
import held_actions
import home_assistant
import models
import remote_tools
import routing_rules
import settings_checks as checks
from click_rules import COMMIT_WORDS, MONEY_WORDS

SWITCH, NUMBER, MODEL, MODELS, NAMES, RULES, CHOICES = "switch", "number", "model", "models", "names", "rules", "choices"
MODEL_LABELS, MODEL_NUMBERS, MODEL_SAMPLING, CONNECTIONS = "model_labels", "model_numbers", "model_sampling", "connections"
ONLINE_MODEL, HOME_DEVICES = "online_model", "home_devices"
SETS = frozenset({MODELS, NAMES, CHOICES})
LISTS = SETS | {RULES}
TABLES = frozenset({MODEL_LABELS, MODEL_NUMBERS, MODEL_SAMPLING, CONNECTIONS, HOME_DEVICES})
MODELS_GROUP, RULES_GROUP, CONNECTIONS_GROUP, HOME_GROUP = "models", "rules", "connections", "home"
GROUPS = {MODELS_GROUP: "Models", RULES_GROUP: "Rules", CONNECTIONS_GROUP: "Connections", HOME_GROUP: "Home devices"}
MORE, FEWER, NO_RULE, BY_ITS_QUESTION = "more", "fewer", "no_rule", "by_its_question"
IN_APPS_SWITCH = "settings_in_apps"
OWNER = "owner"

ALWAYS_ASK_TOOLS = ("homelab__start_guest", "homelab__restart_guest", "homelab__stop_guest", "homelab__pufferpanel_power",
                    "homelab__media_scan", "homelab__media_request", "workspace__own_app_request", "workspace__drive_upload",
                    "workspace__gmail_send")
SHORTEST_UNDO_SECONDS = 5
SAFETY_FLOORS = (
    "The help Arty gives when someone may be in danger, and its checks about self-harm and children, for every model.",
    "Arty's safety instructions and the settings of its room for other people.",
    "Asking first for the tools, button words and commands on Arty's own list. You can add to the list, not take from it.",
    f"At least {SHORTEST_UNDO_SECONDS} seconds to stop a message or a delete.",
    "The short list of tools a model on someone else's server can have, and what may leave your home.",
)


def never(_before, _after, _around) -> str | None:
    return None


@dataclass(frozen=True)
class Setting:
    name: str
    label: str
    help: str
    group: str
    kind: str
    clean: Callable
    default: object = None
    stricter: str | None = None
    asks: Callable = never
    fixed: tuple = ()
    limits: dict = field(default_factory=dict)
    shown: Callable | None = None
    stored: Callable | None = None
    changed_by: str = OWNER
    needs_restart: bool = False


def removed(before, after) -> list:
    return [entry for entry in before or [] if entry not in (after or [])]


def added(before, after) -> list:
    return removed(after, before)


def joined(names) -> str:
    return ", ".join(str(name) for name in names)


def is_measured(value) -> bool:
    return isinstance(value, (bool, int, float))


def loses(before, after) -> bool:
    if isinstance(before, list) and isinstance(after, list):
        return bool(removed(before, after))
    return not (is_measured(before) and is_measured(after)) or after < before


LOOSENS = {MORE: loses, FEWER: lambda before, after: loses(after, before), NO_RULE: lambda _before, _after: False,
           BY_ITS_QUESTION: lambda _before, _after: False}


def is_loosened(setting: Setting, before, after) -> bool:
    return setting.stricter not in LOOSENS or LOOSENS[setting.stricter](before, after)


def weakening(setting: Setting, before, after, around) -> str | None:
    sentence = setting.asks(before, after, around)
    if sentence or not is_loosened(setting, before, after):
        return sentence
    return f"This change to \"{setting.label}\" could protect you less than now."


def when_turned(on: bool, sentence: str):
    return lambda before, after, _around: sentence if after is on and before is not on else None


def asks_about_unruled_main(before, after, around) -> str | None:
    if after and checks.is_without_safety_rules(around.config, after) and after != before:
        return f"{after} answers without Arty's content safety rules, and it would answer every chat."
    return None


def asks_about_unruled_pick(before, after, around) -> str | None:
    if after and after != before and checks.is_without_safety_rules(around.config, after):
        return f"{after} answers without Arty's content safety rules, and some chats would go to it by themselves."
    return None


def asks_about_unruled_models(before, after, around) -> str | None:
    if before and not after and around.config.get(content_rules.UNRESTRICTED_MODELS):
        return "Every model on Arty's engine could answer as Arty, also the ones without Arty's content safety rules."
    unruled = [name for name in added(before, after) if checks.is_without_safety_rules(around.config, name)]
    return f"{joined(unruled)} would answer without Arty's content safety rules." if unruled else None


def asks_about_moved_unruled_models(before, after, around) -> str | None:
    moved = [name for name in [*removed(before, after), *added(before, after)] if checks.is_without_safety_rules(around.config, name)]
    return f"Where you can use {joined(moved)} would change, and it answers without Arty's content safety rules." if moved else None


def asks_about_unruled_route(turned_to: bool, *names, by_rules: bool = False):
    def asks(before, after, around) -> str | None:
        picked = dict.fromkeys(str(around.config.get(name) or "") for name in names)
        unruled = [model for model in picked if checks.is_without_safety_rules(around.config, model)]
        if by_rules and routing_rules.settings_in(around.config):
            unruled += [model for model in unruled_picks(around.config, routing_rules.rules_in(around.config)) if model not in unruled]
        if after is not turned_to or before is turned_to or not unruled:
            return None
        return unruled_route(unruled)
    return asks


def unruled_route(unruled: list) -> str:
    return f"Some chats would go by themselves to {joined(unruled)}, without Arty's content safety rules."


def unruled_picks(config: dict, rules: list) -> list[str]:
    router = config.get(routing_rules.SETTING)
    sizes = {routing_rules.SMALL: "small_model", routing_rules.BIG: "big_model"} if isinstance(router, dict) else {}
    named = dict.fromkeys(router.get(name) for size, name in sizes.items() if any(rule.allows(size) for rule in rules))
    return [model for model in named if model != config.get("model") and checks.is_without_safety_rules(config, model)]


def unruled_picks_of_the_router(config: dict, rules: list) -> list[str]:
    return [] if config.get("one_model") is True else unruled_picks(config, rules)


def when_taken_out(sentence: str):
    return lambda before, after, _around: sentence.format(names=joined(gone)) if (gone := removed(before, after)) else None


def when_put_in(sentence: str):
    return lambda before, after, _around: sentence.format(names=joined(new)) if (new := added(before, after)) else None


def asks_about_fewer_sites(before, after, _around) -> str | None:
    gone = removed(before, after)
    return (f"Arty would stop asking you before it posts, sends or deletes something on {joined(gone)}. It still asks before "
            "spending money.") if gone else None


def asks_about_tools_back(before, after, _around) -> str | None:
    back = removed(before, after)
    return f"Arty could use {joined(back)} again." if back else None


def asks_about_freed_models(before, after, _around) -> str | None:
    freed = added(before, after)
    return (f"Models that match {joined(freed)} would answer without Arty's content safety rules. The checks about self-harm "
            "and children stay on.") if freed else None


def asks_about_less_undo(before, after, _around) -> str | None:
    was = held_actions.DEFAULT_SECONDS if before is None else before
    now = held_actions.DEFAULT_SECONDS if after is None else after
    return f"You would have {now} seconds instead of {was} to stop a message or a delete." if now < was else None


def asks_about_rules_switched_on(before, after, around) -> str | None:
    if not after or before:
        return None
    rules = routing_rules.rules_in(around.config)
    online = [rule.text for rule in rules if rule.reading == routing_rules.MAY_GO_ONLINE]
    unruled = unruled_picks_of_the_router(around.config, rules)
    told = [f"\"{joined(online)}\" would let questions go to an online model by itself."] if online else []
    return " ".join([*told, *([unruled_route(unruled)] if unruled else [])]) or None


def asks_about_online_rules(before, after, around) -> str | None:
    kept_home = [rule for rule in removed(before, after) if checks.reading_of(rule) != routing_rules.MAY_GO_ONLINE]
    is_only_reordered = sorted(map(str, before)) == sorted(map(str, after))
    new = after if is_only_reordered else added(before, after)
    sent = [rule for rule in new if checks.reading_of(rule) == routing_rules.MAY_GO_ONLINE]
    unruled = unruled_picks_of_the_router(around.config, routing_rules.read(new))
    told = [f"Without \"{joined(kept_home)}\", questions it kept at home could go to an online model."] if kept_home else []
    told += [f"\"{joined(sent)}\" lets questions go to an online model by itself."] if sent else []
    told += [unruled_route(unruled)] if unruled else []
    return " ".join(told) or None


def new_secrets(earlier: dict, now: dict) -> list[str]:
    return [told for part, told in (("key", "another key"), ("headers", "other extra headers")) if now[part] != earlier[part]]


def sent_with_new_secrets(around) -> list[str]:
    kept = [(around.saved_providers[item], now) for item, now in around.private.items() if now and item in around.saved_providers]
    return [f"{now['name']} would go out with {' and '.join(new)}" for was, now in kept if (new := new_secrets(was, now))]


def asks_about_connections(before, after, around) -> str | None:
    before, after = before or {}, after or {}
    gone = [before[item]["name"] for item in before if item not in after]
    kept = [(before[item], after[item]) for item in after if item in before]
    moved = [f"{now['name']} would go to {now['address']}" for was, now in kept if now["address"] != was["address"]]
    swapped = sent_with_new_secrets(around)
    dearer = [now["name"] for was, now in kept if could_cost_more(was, now)]
    without_headers = [before[item]["name"] for item in before if item not in after and before[item]["header_names"]]
    uncounted = [name for was, now in kept if now.get("monthly_cap") is not None for name in models_now_for_nothing(was, now)]
    told = [f"The key of {joined(gone)} is deleted too. Undo brings the connection back, but you have to type its key again."] if gone else []
    told += [f"The extra headers of {joined(without_headers)} aren't kept either: type them again under Connections after an undo."] \
        if without_headers else []
    told += [f"Questions for {joined(moved)} from now on."] if moved else []
    told += [f"Questions for {joined(swapped)}, so they could reach another account."] if swapped else []
    told += [f"{joined(dearer)} could spend more money each month than now."] if dearer else []
    told += [f"{joined(uncounted)} has a price of 0, so the monthly limit can't stop what it spends."] if uncounted else []
    return " ".join(told) or None


def is_a_higher_cap(before: dict, after: dict) -> bool:
    was, now = before.get("monthly_cap"), after.get("monthly_cap")
    return was is not None and (now is None or now > was)


def has_a_lower_price(before: dict, after: dict) -> bool:
    earlier = {model["model"]: model for model in before["models"]}
    pairs = [(earlier[model["model"]][price], model[price]) for model in after["models"] if model["model"] in earlier
             for price in ("input_price", "output_price")]
    return any(was is not None and now is not None and now < was for was, now in pairs)


def models_now_for_nothing(before: dict, after: dict) -> list[str]:
    earlier = {model["model"]: model for model in before["models"]}
    return [model["model"] for model in after["models"]
            if any(model[price] == 0 and earlier.get(model["model"], {}).get(price) is None for price in ("input_price", "output_price"))]


def could_cost_more(before: dict, after: dict) -> bool:
    return is_a_higher_cap(before, after) or after.get("monthly_cap") is not None and has_a_lower_price(before, after)


def asks_about_sending(sentence: str):
    return lambda before, after, _around: sentence if after and after != before else None


def asks_about_home_changes(before, after, _around) -> str | None:
    was, now = before or {}, after or {}
    new = [device for device, tick in now.items() if tick == home_assistant.MAY_CHANGE and was.get(device) != tick]
    return (f"Arty could change {joined(new)} after a yes from you each time, and a mistake there could let someone in, burn or "
            "flood.") if new else None


def undo_seconds(config: dict):
    return held_actions.window_seconds(config) if held_actions.SWITCH in config else None


def sight(config: dict):
    return browser_sight.is_on(config) if "browse_by_sight" in config else None


def stored_sight(value, earlier):
    return {**earlier, "enabled": value} if isinstance(earlier, dict) else value


def limits(low, high, unit: str = "") -> dict:
    return {"low": low, "high": high, "unit": unit}


def number_setting(name, label, help_text, group, low, high, default, unit="", **more) -> Setting:
    return Setting(name, label, help_text, group, NUMBER, checks.number(low, high), default, limits=limits(low, high, unit), **more)


def switch_setting(name, label, help_text, group, default, **more) -> Setting:
    return Setting(name, label, help_text, group, SWITCH, more.pop("clean", checks.switch), default, **more)


MODEL_SETTINGS = (
    Setting("model", "Main model", "The model that answers your chats.", MODELS_GROUP, MODEL, checks.chat_model,
            asks=asks_about_unruled_main, limits={"required": True}, stricter=BY_ITS_QUESTION),
    Setting("arty_models", "Models Arty may use", "Only these can answer as Arty. An empty list means every model.", MODELS_GROUP,
            MODELS, checks.entries(checks.any_model), [], asks=asks_about_unruled_models, stricter=BY_ITS_QUESTION),
    switch_setting("one_model", "Use the main model for everything", "Code and pictures go to the main model too, when it can see.",
                   MODELS_GROUP, False, stricter=BY_ITS_QUESTION, asks=asks_about_unruled_route(False, "coding_model", "vision_model", by_rules=True)),
    Setting("coding_model", "Model for code", "Used for code when the main model doesn't do everything.", MODELS_GROUP, MODEL,
            checks.model_or_none(), "", asks=asks_about_unruled_pick, stricter=BY_ITS_QUESTION),
    switch_setting("route_coding_chats", "Send code to the model for code", "", MODELS_GROUP, True,
                   stricter=BY_ITS_QUESTION, asks=asks_about_unruled_route(True, "coding_model")),
    Setting("vision_model", "Model for pictures", "Looks at pictures and videos.", MODELS_GROUP, MODEL,
            checks.model_or_none("vision", "{name} can't see pictures."), "", asks=asks_about_unruled_pick, stricter=BY_ITS_QUESTION),
    switch_setting("route_picture_chats", "Send pictures to the model for pictures", "", MODELS_GROUP, True,
                   stricter=BY_ITS_QUESTION, asks=asks_about_unruled_route(True, "vision_model")),
    Setting("audio_model", "Model for sound", "Listens to recordings.", MODELS_GROUP, MODEL,
            checks.model_or_none("audio", "{name} can't listen to sound."), "", asks=asks_about_unruled_pick, stricter=BY_ITS_QUESTION),
    Setting("solo_models", "Models for plain chats", "Can be picked for a chat without Arty, its tools or its memory.", MODELS_GROUP,
            MODELS, checks.entries(checks.any_model), [], stricter=BY_ITS_QUESTION, asks=asks_about_moved_unruled_models),
    Setting("helper_models", "Helper models", "Kept for small jobs, such as looking at pictures, and left out of the list of chat models.",
            MODELS_GROUP, MODELS, checks.entries(checks.any_model), [], stricter=BY_ITS_QUESTION, asks=asks_about_moved_unruled_models),
    Setting("manual_rpc_models", "Models that also need your PC's graphics card",
            "They only run while the PC shares its card, and Arty never starts them by itself.", MODELS_GROUP, MODELS,
            checks.entries(checks.any_model), [], stricter=NO_RULE),
    Setting("model_labels", "Names you see", "What the apps call each model.", MODELS_GROUP, MODEL_LABELS, checks.label, {},
            stricter=NO_RULE),
    switch_setting("model_windows.enabled", "Give models their own reading size", "Off means every model uses the usual reading size.",
                   MODELS_GROUP, False, stricter=NO_RULE),
    Setting("model_windows.num_ctx", "Reading size of a model", "How much text it can keep in mind, in tokens. More needs more graphics memory.",
            MODELS_GROUP, MODEL_NUMBERS, checks.window, {}, limits=limits(checks.LOWEST_WINDOW, checks.HIGHEST_WINDOW, "tokens"),
            stricter=NO_RULE),
    Setting("agent_options.models", "How a model picks its words", "Lower numbers make it steadier, higher ones more varied.",
            MODELS_GROUP, MODEL_SAMPLING, checks.sampling, {}, limits={"fields": checks.SAMPLING_LIMITS}, stricter=NO_RULE),
    number_setting("options.num_ctx", "Usual reading size", "For models without a size of their own.", MODELS_GROUP,
                   checks.LOWEST_WINDOW, checks.HIGHEST_WINDOW, models.DEFAULT_CONTEXT_TOKENS, "tokens", stricter=NO_RULE),
    number_setting("vram_budget_mb", "Graphics memory for models",
                   "The most your graphics card gives to models. Keep it a little under what the card has.", MODELS_GROUP, 512, 1_000_000,
                   models.VRAM_BUDGET_MB, "MB", stricter=NO_RULE),
)

RULE_SETTINGS = (
    Setting("approval.always", "Tools that always ask", "An Allow card comes before each use.", RULES_GROUP, NAMES,
            checks.entries(checks.hub_tool, fixed=ALWAYS_ASK_TOOLS), [], fixed=ALWAYS_ASK_TOOLS,
            stricter=MORE, asks=when_taken_out("Arty would stop asking you before it uses {names}.")),
    Setting("approval.domains", "Websites where Arty asks first", "Before it posts, sends, downloads or deletes something there.",
            RULES_GROUP, NAMES, checks.entries(checks.site), [], asks=asks_about_fewer_sites, stricter=MORE),
    Setting("approval.commit_words", "Button words that ask", "Words you add ask as well as the ones Arty knows.", RULES_GROUP, NAMES,
            checks.entries(checks.one_word, fixed=COMMIT_WORDS), [], fixed=COMMIT_WORDS,
            stricter=MORE, asks=when_taken_out("Arty would stop asking you before it presses a button that says {names}.")),
    Setting("approval.money_words", "Button words about money that ask", "Words about spending money.", RULES_GROUP, NAMES,
            checks.entries(checks.one_word, fixed=MONEY_WORDS), [], fixed=MONEY_WORDS,
            stricter=MORE, asks=when_taken_out("Arty would stop asking you before it presses a button that says {names}.")),
    switch_setting("approval.only_named_apps_approve", "Only apps that say their name can allow something",
                   "Stops the spoken yes of a voice program from another maker.", RULES_GROUP, False,
                   asks=when_turned(True, "A yes from a program that doesn't say its name, such as a browser chat or a Wyoming speaker, would no "
                                          "longer count. Arty's own apps say their name."), stricter=MORE),
    Setting("hidden_tools", "Tools switched off", "Arty can't use these at all. A * stands for any letters.", RULES_GROUP, NAMES,
            checks.entries(checks.tool_pattern), [], asks=asks_about_tools_back, stricter=MORE),
    Setting("remote_tools", "Tools for models on other servers", "", RULES_GROUP, CHOICES,
            checks.entries(checks.remote_tool), [], limits={"choices": list(remote_tools.ALLOWED)},
            stricter=FEWER, asks=when_put_in("A model on someone else's server could also use {names}.")),
    Setting(held_actions.SWITCH, "Time to stop a message or a delete", "", RULES_GROUP, NUMBER,
            checks.number(SHORTEST_UNDO_SECONDS, held_actions.MOST_SECONDS), held_actions.DEFAULT_SECONDS, asks=asks_about_less_undo,
            limits=limits(SHORTEST_UNDO_SECONDS, held_actions.MOST_SECONDS, "seconds"), shown=undo_seconds,
            stored=lambda value, _earlier: {"seconds": value}, stricter=MORE),
    number_setting("max_tool_rounds", "Most steps in one reply", "", RULES_GROUP, 1, 50, 12, "steps", stricter=NO_RULE),
    number_setting("background.max_rounds", "Most steps in a background task", "", RULES_GROUP, 1, 100, 30, "steps", stricter=NO_RULE),
    switch_setting("background.snapshot_before_desktop_work", "Save the desktop before background work on it", "", RULES_GROUP, False,
                   asks=when_turned(False, "A background task could change Arty's desktop with no saved copy to go back to."),
                   stricter=MORE),
    switch_setting("split_reader.enabled", "Read web pages and mail apart",
                   "A second reader without tools reads them, so words hidden in a page can't steer Arty.", RULES_GROUP, False,
                   asks=when_turned(False, "Text from web pages and mail would go straight to the model that has your tools."),
                   stricter=MORE),
    switch_setting("browse_by_sight", "Click on pages by looking at them", "Used when a page can't be read the usual way.", RULES_GROUP,
                   False, shown=sight, stored=stored_sight,
                   asks=when_turned(True, "Arty could click on spots of a page it only sees as a picture."), stricter=FEWER),
    Setting(content_rules.UNRESTRICTED_MODELS, "Models without content safety rules", "Names or patterns, such as *-abl.", RULES_GROUP,
            NAMES, checks.entries(checks.model_pattern), [], asks=asks_about_freed_models, stricter=FEWER),
    switch_setting(content_rules.UNRESTRICTED_APPROVALS, "Those models still ask before they act", "", RULES_GROUP, True,
                   clean=checks.only_on("This stays on: every model asks before it acts in your name."), fixed=(True,), stricter=MORE),
    switch_setting("request_router.enabled", "Pick the model by your own rules", "", RULES_GROUP, False,
                   stricter=BY_ITS_QUESTION, asks=asks_about_rules_switched_on),
    Setting("request_router.rules", "Your rules for picking the model",
            "One rule a line, such as \"coding goes to the big model\" or \"never send anything about chess online\".", RULES_GROUP, RULES,
            checks.entries(checks.routing_rule, most=30), [], asks=asks_about_online_rules, stricter=BY_ITS_QUESTION),
)

CONNECTION_SETTINGS = (
    Setting("providers", "Online model services", "Each with its address, key and models. Nothing goes online until you pick one.",
            CONNECTIONS_GROUP, CONNECTIONS, checks.provider, {}, asks=asks_about_connections, stricter=BY_ITS_QUESTION),
    Setting("auto_model", "Online model for hard questions", "Arty Auto may send a hard, general question to it.", CONNECTIONS_GROUP,
            ONLINE_MODEL, checks.online_choice, "",
            asks=asks_about_sending("Arty Auto would send some of your questions to this service without asking each time."),
            stricter=BY_ITS_QUESTION),
    Setting("takeover_model", "Online model when home doesn't answer", "", CONNECTIONS_GROUP, ONLINE_MODEL, checks.online_choice, "",
            asks=asks_about_sending("When the model at home doesn't answer, your question could go to this service without asking."),
            stricter=BY_ITS_QUESTION),
)

HOME_SETTINGS = (
    Setting(home_assistant.APP_SETTING, "Devices Arty may use", "Tick what Arty may use at home. It asks you before it changes one.", HOME_GROUP,
            HOME_DEVICES, checks.home_tick, {}, asks=asks_about_home_changes, shown=home_assistant.shown_choice,
            limits={"most": home_assistant.MOST_DEVICES}, stricter=BY_ITS_QUESTION),
)

SETTINGS = {setting.name: setting for setting in (*MODEL_SETTINGS, *RULE_SETTINGS, *CONNECTION_SETTINGS, *HOME_SETTINGS)}

FILE_ONLY = {
    IN_APPS_SWITCH: "Changing settings in the apps",
    "agent_options.num_predict": "Longest reply when working with tools",
    "agent_options.repeat_penalty": "Avoiding repeated words when working with tools",
    "agent_options.sampling": "Which set of word-picking numbers is used",
    "agent_options.steady": "The steady word-picking numbers",
    "allow_toolless_models": "Models without tools",
    "always_tools": "Tools shown to the model every time",
    "approval.command_patterns": "Commands that ask first (safety rule)",
    "assistant_name": "Arty's name",
    "auto_memory": "Remembering things from chats by itself",
    "busy_gpu": "Hours when the graphics card is taken",
    "check_up_after_update": "Checking the main model once after an update",
    "conversations_dir": "Folder of past chats",
    "crisis_help": "The help line shown in a crisis (safety rule)",
    "desktop_console": "How to reach Arty's desktop",
    "desktop_look": "Arty's own time on its desktop",
    "email_watch": "Watching your mail",
    "exact_name_words": "Words that must be in a model's name",
    "example_checks": "Languages whose code is tried on examples",
    "expiry_watch": "Domains and certificates to watch",
    "fact_check": "Checking facts in answers",
    "follow_ups": "Asking later how something went",
    "jobs": "Limits of background jobs",
    "keep_alive": "How long a model stays loaded",
    "later_queue": "Answering later",
    "learn_from_failures": "Training files made of failed tasks",
    "live_camera": "The live camera in a chat",
    "lookups": "What Arty looks up before it answers",
    "manual_rpc_connected_silence_seconds": "How long a silent PC stays connected",
    "manual_rpc_patience_seconds": "How long to wait for the PC",
    "manual_rpc_quiet_seconds": "When the PC counts as gone",
    "mark_fixed_prompt": "Telling the engine which start of a prompt it may keep on disk",
    "memory_tidy": "The nightly tidy-up of the memory",
    "model_aliases": "Short names of models",
    "model_strengths": "What each model is good at",
    "options.num_predict": "Longest reply",
    "options.repeat_penalty": "Avoiding repeated words",
    "options.temperature": "How varied its wording is",
    "own_memories": "The memories a chat starts with",
    "pc_takeover": "Taking over Arty's own PC",
    "persona": "Persona text",
    "persona_file": "Persona file",
    "persona_style": "Persona of an imported file",
    "pictures": "Making pictures",
    "ratings": "Rating replies",
    "reads_found_pages": "Reading the best page of a search",
    "recent_exchanges": "Earlier messages it starts with",
    "remote_desktop_tools": "Desktop tools for models on other servers (safety rule)",
    "request_router.big_model": "Big model for your rules",
    "request_router.router_model": "Model that sorts by your rules",
    "request_router.small_model": "Small model for your rules",
    "room": "Room for other people (safety rule)",
    "safety_prompt": "Safety instructions (safety rule)",
    "safety_prompt_file": "File of the safety instructions (safety rule)",
    "server_alerts": "Alerts about your servers",
    "side_job_seconds_scale": "Time given to small side jobs",
    "site_grading": "Grading a website you name",
    "split_reader.model": "Model that reads pages apart",
    "split_reader.seconds": "Time to read a page apart",
    "starter_deck": "First revision cards",
    "system_prompt": "Instructions",
    "system_prompt_file": "File of the instructions",
    "test_mode": "How long a test is kept",
    "think": "Thinking before it answers",
    "think_for": "Questions it always thinks about",
    "time_zone": "Time zone",
    "time_zone_label": "Name of the time zone",
    "tool_budget": "How many tools a model sees",
    "tool_budget_by_size": "How many tools a model of each size sees",
    "tool_groups": "Groups of tools and their words",
    "understanding_pass": "Working out a request before it starts",
    "unknowable_gate": "Saying when something can't be known",
    "user_name": "Your name",
    "wait_estimates": "Saying how long a wait is",
    "wake_pc": "Waking your PC",
    "watchers": "Watchers",
    "weather": "Your town for the weather",
    "writes_in_owner_voice": "Writing in your voice",
}
FILE_ONLY_RESTARTS = frozenset({"user_name"})

SERVICES = {
    "ARTY_ENGINE_KEY": "Key of Arty's engine",
    "ARTY_API_KEY": "Key for your apps",
    "ROOM_API_KEY": "Key of the room for other people",
    "ALERT_TOKEN": "Alerts from your own monitoring",
    "ARTY_SPEECH_ADDRESS": "Arty's speaking voice",
    "ARTY_VOICE_CHECKER_URL": "Voice check",
    "VOICE_ID_MODEL": "Voice model for the phone",
    "BRAIN_STARFIRE_URL": "starfire",
    "CALENDAR_ICS_URLS": "Calendars to read",
    "CALENDAR_OWN_ICS_URLS": "Which of those are only your own",
    "CODE_RUNNER_URL": "Code runner",
    "CODE_RUNNER_TOKEN": "Key of the code runner",
    "DOCS_LIBRARY_URL": "Offline docs library",
    "IMAGE_GEN_URL": "Picture maker",
    "IMAGE_GEN_KEY": "Key of the picture maker",
    "BRAIN_SHARE_URL": "Address of share links",
}


def in_group(group: str) -> list[Setting]:
    return [setting for setting in SETTINGS.values() if setting.group == group]


def is_covered(name: str) -> bool:
    return name in SETTINGS or name in FILE_ONLY


def is_known(name: str, value) -> bool:
    if is_covered(name):
        return True
    return isinstance(value, dict) and bool(value) and all(is_covered(f"{name}.{part}") for part in value)


def file_only() -> list[dict]:
    return [{"name": name, "label": label, "needs_restart": name in FILE_ONLY_RESTARTS} for name, label in FILE_ONLY.items()]


def services() -> list[dict]:
    return [{"name": name, "label": label, "is_set": bool(os.environ.get(name, "").strip()), "needs_restart": True}
            for name, label in SERVICES.items()]
