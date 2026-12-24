import re

import web_pages

from sandbox_rules import ToolPolicy
from tool_places import CODE_RUNNER, OWN_APPS_LIST, TOOL_HUB

NETWORK, FILES, PC_CONTROL, MEMORY_READ = "network", "files", "pc_control", "memory_read"
KINDS = frozenset({NETWORK, FILES, PC_CONTROL, MEMORY_READ})
LISTS, SWITCHES = (NETWORK, FILES), (PC_CONTROL, MEMORY_READ)
MOST_LISTED = 10
MOST_HOST_CHARS = 100
MOST_FOLDER_CHARS = 100
MOST_NAMED_CHARS = 100
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])")
FOLDER = re.compile(r"~(?:/[A-Za-z0-9](?:[A-Za-z0-9 _.-]*[A-Za-z0-9_-])?)+")
REACH = "Send to and read from these web addresses, and no others: {listed}."
READ_FILES = "Read files in these folders on your PC, and no others: {listed}. It can't change them."
LISTED_BELOW = "the {count} listed below"
CONTROL = "Ask for actions on your PC (open apps, click, type, write files). Each one still needs your own OK."
REMEMBERED = "Read what I remember about you."
COULD_SEND = "Together these mean it could send your files or memory to those web addresses."
NOTHING = "It asks for no permissions: no web addresses, no files, no PC control and no memory."


class PluginError(ValueError):
    pass


def is_public_host(value) -> bool:
    return isinstance(value, str) and len(value) <= MOST_HOST_CHARS and bool(HOST.fullmatch(value)) \
        and not web_pages.is_home_address(f"https://{value}/")


def is_plain_folder(value) -> bool:
    return isinstance(value, str) and len(value) <= MOST_FOLDER_CHARS and bool(FOLDER.fullmatch(value))


FITS = {NETWORK: is_public_host, FILES: is_plain_folder}
WANTED = {NETWORK: "full public host names, such as api.example.org",
          FILES: "folders inside your home folder, such as ~/Notes, and never the whole home folder or a hidden one"}


def checked(given) -> dict:
    if not isinstance(given, dict):
        raise PluginError("its permissions aren't a list of named permissions")
    if unknown := sorted(set(given) - KINDS):
        raise PluginError(f"it asks for a permission I don't know: {unknown[0][:40]!r}")
    for kind in LISTS:
        values = given.get(kind, [])
        if not isinstance(values, list) or len(values) > MOST_LISTED or not all(map(FITS[kind], values)):
            raise PluginError(f"its {kind} permission must be at most {MOST_LISTED} {WANTED[kind]}")
    for kind in SWITCHES:
        if not isinstance(given.get(kind, False), bool):
            raise PluginError(f"its {kind} permission must be true or false")
    return {**{kind: sorted(set(given.get(kind, []))) for kind in LISTS}, **{kind: given.get(kind, False) for kind in SWITCHES}}


def is_covered(folder: str, folders: list[str]) -> bool:
    return any(folder == granted or folder.startswith(granted + "/") for granted in folders)


def more_than(asked: dict, granted: dict) -> dict:
    return {NETWORK: [host for host in asked[NETWORK] if host not in granted[NETWORK]],
            FILES: [folder for folder in asked[FILES] if not is_covered(folder, granted[FILES])],
            **{kind: asked[kind] and not granted[kind] for kind in SWITCHES}}


def named(values: list[str]) -> str:
    return ", ".join(values)


def is_too_long_to_name(values: list[str]) -> bool:
    return len(named(values)) > MOST_NAMED_CHARS


def named_or_counted(values: list[str]) -> str:
    return LISTED_BELOW.format(count=len(values)) if is_too_long_to_name(values) else named(values)


def lines(permissions: dict, shown=named) -> list[str]:
    found = []
    if permissions[MEMORY_READ]:
        found.append(REMEMBERED)
    if permissions[PC_CONTROL]:
        found.append(CONTROL)
    if permissions[NETWORK]:
        found.append(REACH.format(listed=shown(permissions[NETWORK])))
    if permissions[FILES]:
        found.append(READ_FILES.format(listed=shown(permissions[FILES])))
    return found


def warning(permissions: dict) -> str:
    return COULD_SEND if permissions[NETWORK] and (permissions[FILES] or permissions[MEMORY_READ]) else ""


def policy_for(permissions: dict) -> ToolPolicy:
    hub = (TOOL_HUB,) if permissions[FILES] or permissions[MEMORY_READ] else ()
    return ToolPolicy(reads=(OWN_APPS_LIST,) if permissions[NETWORK] else (), desktop_reads=tuple(permissions[FILES]),
                      hosts=(CODE_RUNNER, *hub, *permissions[NETWORK]))
