import click_rules
import connections
import page_target
import policy

PAGE_OPENER, PAGE_READER = "workspace__browser_open", "workspace__browser_read"
NAMES_TOOL = "workspace__browser_listed"
TOOLS = frozenset({NAMES_TOOL})
MOST_LISTED_CHARS = 1_000_000


def asked_about(arguments: dict) -> dict:
    if "keys" in arguments:
        return {"keys": str(arguments["keys"])}
    try:
        read = page_target.read(arguments.get("target"))
    except page_target.UnclearTarget:
        return {}
    return {"target": read.text}


def know_the_page(name: str, context: dict, arguments: dict | None = None) -> None:
    if name not in policy.PAGE_ACTIONS:
        return
    if policy.page_unknown(name, context) and PAGE_READER in connections.hub.routes:
        policy.remember_tool_result(context, PAGE_READER, connections.hub.call(PAGE_READER, {}))
    can_be_asked = NAMES_TOOL in connections.hub.routes
    policy.remember_listing(context, connections.hub.call(NAMES_TOOL, asked_about(arguments or {}), limit=MOST_LISTED_CHARS) if can_be_asked else "")


def address_now() -> str:
    context: dict = {}
    if NAMES_TOOL in connections.hub.routes:
        policy.remember_listing(context, connections.hub.call(NAMES_TOOL, {}, limit=MOST_LISTED_CHARS))
    return context.get("url") or ""


def is_as_agreed(call: dict, context: dict) -> bool:
    if call.get("name") not in policy.PAGE_ACTIONS:
        return True
    arguments, now = call.get("arguments") or {}, dict(context)
    know_the_page(call["name"], now, arguments)
    if seen_at(call["name"], arguments, now) == seen_at(call["name"], arguments, context):
        return True
    note_a_late_yes(call["name"], arguments, context, now)
    return False


def note_a_late_yes(name: str, arguments: dict, context: dict, now: dict) -> None:
    context["late_yeses"] = context.get("late_yeses", 0) + 1
    if context["late_yeses"] >= click_rules.FAILED_YESES:
        what = click_rules.what_changed(policy.detail_at(name, arguments, context), policy.detail_at(name, arguments, now))
        context["gave_up"] = click_rules.PAGE_KEEPS_CHANGING.format(what=what)


def outcome_of_a_press(call: dict, context: dict, outcome: str) -> str:
    if call["name"] not in policy.PAGE_ACTIONS:
        return outcome
    if not click_rules.NOT_AS_AGREED.match(outcome):
        context.pop("late_yeses", None)
        return outcome
    arguments, now = call.get("arguments") or {}, dict(context)
    know_the_page(call["name"], now, arguments)
    note_a_late_yes(call["name"], arguments, context, now)
    return context.get("gave_up") or outcome


def seen_at(name: str, arguments: dict, context: dict) -> tuple:
    return (policy.is_unseen_press(name, arguments, context), policy.what_a_call_is_about(name, arguments, context), context.get("focus") or {},
            policy.look_at(name, arguments, context), bool(context.get("cannot_tie")))
