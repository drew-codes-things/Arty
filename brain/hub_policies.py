from sandbox_rules import ADDRESS, DESKTOP_HOME, DESKTOP_TEMP, PUBLIC_WEB, READ, WRITE, ToolPolicy
from tool_places import OWN_APPS_LIST, TOOL_HUB

DESKTOP_FILES = (DESKTOP_HOME, DESKTOP_TEMP)
DESKTOP_READER = ToolPolicy(hosts=(TOOL_HUB,), desktop_reads=DESKTOP_FILES, arguments={"path": READ})
DESKTOP_WRITER = ToolPolicy(hosts=(TOOL_HUB,), desktop_writes=DESKTOP_FILES, arguments={"path": WRITE})
HUB_ONLY = ToolPolicy(hosts=(TOOL_HUB,))

POLICIES = {
    "fetch__fetch": ToolPolicy(reads=(OWN_APPS_LIST,), hosts=(PUBLIC_WEB,), arguments={"url": ADDRESS}),
    "workspace__read_file": DESKTOP_READER,
    "workspace__list_files": DESKTOP_READER,
    "workspace__browser_upload": DESKTOP_READER,
    "workspace__write_file": DESKTOP_WRITER,
    "workspace__edit_file": DESKTOP_WRITER,
}
SERVER_POLICIES = {
    "time__*": HUB_ONLY,
    "sequential_thinking__*": HUB_ONLY,
}
ON_DEFAULT = ("memory__*", "fetch__*", "workspace__*", "research__*", "homelab__*")
