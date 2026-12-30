import connections
import policy

PAGE_READER = "workspace__browser_read"
NAMES_TOOL = "workspace__browser_listed"
TOOLS = frozenset({NAMES_TOOL})
MOST_LISTED_CHARS = 1_000_000


def know_the_page(name: str, context: dict) -> None:
    if name not in policy.PAGE_ACTIONS:
        return
    if policy.page_unknown(name, context) and PAGE_READER in connections.hub.routes:
        policy.remember_tool_result(context, PAGE_READER, connections.hub.call(PAGE_READER, {}))
    can_be_asked = NAMES_TOOL in connections.hub.routes
    policy.remember_listing(context, connections.hub.call(NAMES_TOOL, {}, limit=MOST_LISTED_CHARS) if can_be_asked else "")


def is_as_agreed(call: dict, context: dict) -> bool:
    if call.get("name") not in policy.PAGE_ACTIONS:
        return True
    now = dict(context)
    know_the_page(call["name"], now)
    return seen_by(call, now) == seen_by(call, context)


def seen_by(call: dict, context: dict) -> tuple:
    return policy.what_a_call_is_about(call["name"], call.get("arguments") or {}, context), context.get("focus") or {}
