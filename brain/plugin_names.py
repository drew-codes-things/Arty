PREFIX = "plugin__"
SEPARATOR = "__"


def tool_name(plugin: str, tool: str) -> str:
    return f"{PREFIX}{plugin.replace('-', '_')}{SEPARATOR}{tool}"


def is_plugin_tool(name: str) -> bool:
    return str(name).startswith(PREFIX)
