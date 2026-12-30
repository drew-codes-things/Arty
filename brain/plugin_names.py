PREFIX = "plugin__"
SEPARATOR = "__"


def owner_prefix(plugin: str) -> str:
    return f"{PREFIX}{plugin.replace('-', '_')}{SEPARATOR}"


def tool_name(plugin: str, tool: str) -> str:
    return f"{owner_prefix(plugin)}{tool}"


def is_plugin_tool(name: str) -> bool:
    return str(name).startswith(PREFIX)
