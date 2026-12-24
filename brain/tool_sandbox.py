import contextlib
import fnmatch
import functools
import ipaddress
import logging
import os
import posixpath
import re
import site
import sys
import sysconfig
import threading
import urllib.parse
import zoneinfo

import hub_policies
import native_tools
import plugin_store
import sharing
import turn_limits
import turn_trace
import web_host
import web_pages

from sandbox_rules import (ADDRESS, DESKTOP_HOME, PUBLIC_WEB, READ, WRITE, ToolPolicy, confined_tools, label_of,
                           values_of)

log = logging.getLogger("brain")

REFUSED_START = "Refused:"
RULES_NAME = "sandbox rules"
NOTHING_ALLOWED = ToolPolicy()
DESKTOP_PROJECTS = "~/projects"
DESKTOP_ROOT_USER = "root"
CONTROL_OR_BACKSLASH = re.compile(r"[\\\x00-\x1f\x7f]")
NAMES_A_VARIABLE = re.compile(r"\$|%[^%/\s]*%|`")
SHOWN_CHARS = 200
CODE_SUFFIXES = (".py", ".pyc", ".pyi", ".so", ".pth")
CACHE_FOLDER = "__pycache__"
IMPORT_PATHS_KEPT = 8
LISTING_EVENTS = ("os.listdir", "os.scandir")
ABSTRACT_SOCKET_START = "\x00"
SYSTEM_DATA = ("/usr/share/zoneinfo", "/etc/localtime", "/etc/mime.types", "/usr/share/mime", "/etc/ssl",
               "/usr/share/ca-certificates", "/usr/lib/locale", "/usr/share/locale")
IN_MEMORY_DATABASES = ("", ":memory:")
SQLITE_URI_START = "file:"
NO_DIRECTORY_FD = (None, -1, -100)
OPEN_FOR_WRITING = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
WRITING_MODES = frozenset("wax+")
SHELL_PROGRAM = "sh"
FILE_EVENTS = {
    "os.listdir": (READ, (0,), ()),
    "os.scandir": (READ, (0,), ()),
    "os.remove": (WRITE, (0,), (1,)),
    "os.rmdir": (WRITE, (0,), (1,)),
    "os.mkdir": (WRITE, (0,), (2,)),
    "os.rename": (WRITE, (0, 1), (2, 3)),
    "os.link": (WRITE, (0, 1), (2, 3)),
    "os.symlink": (WRITE, (1,), (2,)),
    "os.truncate": (WRITE, (0,), ()),
    "os.chmod": (WRITE, (0,), (2,)),
    "os.chown": (WRITE, (0,), (3,)),
    "os.utime": (WRITE, (0,), (3,)),
    "os.setxattr": (WRITE, (0,), ()),
    "os.removexattr": (WRITE, (0,), ()),
    "sqlite3.connect": (WRITE, (0,), ()),
}
LOOKUP_EVENTS = ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyname_ex", "socket.gethostbyaddr")
LINE_OPENED = "socket.connect"
SOCKET_EVENTS = (LINE_OPENED, "socket.sendto")
PROGRAM_EVENTS = {"subprocess.Popen": (0, 1), "os.exec": (0, None), "os.posix_spawn": (0, None), "os.spawn": (1, None)}
WATCHED_EVENTS = frozenset({"open", *FILE_EVENTS, *LOOKUP_EVENTS, *SOCKET_EVENTS, *PROGRAM_EVENTS, "os.system"})
VERBS = {READ: "reading", WRITE: "writing"}

inside_the_watch = threading.local()
installed = threading.Event()


class ToolRefused(PermissionError):
    pass


class PathRefused(ValueError):
    pass


def explicit_policies() -> dict:
    return {**native_tools.NATIVE_POLICIES, **hub_policies.POLICIES}


def deliberate_defaults() -> tuple:
    return (*native_tools.NATIVE_ON_DEFAULT, *hub_policies.ON_DEFAULT)


def matching(name: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def policy_for(name: str) -> ToolPolicy | None:
    explicit = explicit_policies()
    if name in explicit:
        return explicit[name]
    if plugin_store.is_plugin_tool(name):
        return plugin_store.policy_of(name)
    if name in native_tools.NATIVE_ON_DEFAULT:
        return None
    for pattern, policy in hub_policies.SERVER_POLICIES.items():
        if fnmatch.fnmatchcase(name, pattern):
            return policy
    if matching(name, hub_policies.ON_DEFAULT):
        return None
    return NOTHING_ALLOWED


def shown(value) -> str:
    return "".join(character if character.isprintable() else "?" for character in str(value))[:SHOWN_CHARS]


def listed(entries, place: str = "") -> str:
    names = [f"{place}{label_of(entry)}" for entry in entries]
    return ", ".join(names) if names else "nothing"


def desktop_home() -> str:
    user = str(sharing.remote.USER or "").strip()
    return f"/{DESKTOP_ROOT_USER}" if user == DESKTOP_ROOT_USER else f"/home/{user}"


def desktop_path(raw) -> str:
    text = str(raw if raw is not None else "").strip()
    if CONTROL_OR_BACKSLASH.search(text):
        raise PathRefused("it holds a backslash or a control character")
    if NAMES_A_VARIABLE.search(text):
        raise PathRefused("it names a variable or a command, which is never expanded")
    if text.startswith(DESKTOP_HOME) and text != DESKTOP_HOME and not text.startswith(DESKTOP_HOME + "/"):
        raise PathRefused("it starts with ~name, another account's home folder")
    if not text:
        text = DESKTOP_PROJECTS
    elif not text.startswith(("/", DESKTOP_HOME)):
        text = f"{DESKTOP_PROJECTS}/{text}"
    if text.startswith(DESKTOP_HOME):
        text = desktop_home() + text[len(DESKTOP_HOME):]
    return "/" + posixpath.normpath(text).lstrip("/")


def is_at_or_inside(path: str, root: str) -> bool:
    folder = root.rstrip("/")
    return path == root or not folder or path.startswith(folder + "/")


def files_rule(kind: str, entries, path: str, place: str = "") -> str:
    if not entries:
        return f"allow no {VERBS[kind]} of files, so not {shown(path)}"
    return f"allow {VERBS[kind]} only in {listed(entries, place)}, not {shown(path)}"


def desktop_roots(entries) -> list[str]:
    roots = []
    for entry in entries:
        for value in values_of(entry):
            try:
                roots.append(desktop_path(value))
            except PathRefused as error:
                log.warning("tool sandbox: the desktop folder %s in a policy isn't used: %s", shown(value), error)
    return roots


def desktop_argument_problem(policy: ToolPolicy, kind: str, value) -> str | None:
    entries = policy.desktop_reads + policy.desktop_writes if kind == READ else policy.desktop_writes
    try:
        path = desktop_path(value)
    except PathRefused as error:
        return f"refuse the path {shown(value)}: {error}"
    if any(is_at_or_inside(path, root) for root in desktop_roots(entries)):
        return None
    return files_rule(kind, entries, path, "desktop ")


def is_public_web_host(host: str) -> bool:
    try:
        plain = web_host.canonical_host(host)
    except web_host.UnclearAddress:
        return False
    if not plain:
        return False
    bracketed = f"[{plain}]" if ":" in plain else plain
    return not web_pages.is_home_address(f"http://{bracketed}/")


def named_host(value: str) -> str:
    try:
        return web_host.host_of(value) if "://" in value else web_host.canonical_host(value)
    except web_host.UnclearAddress:
        return ""


def may_reach(policy: ToolPolicy, host: str) -> bool:
    for entry in policy.hosts:
        if entry == PUBLIC_WEB:
            if is_public_web_host(host):
                return True
            continue
        if host in {named_host(value) for value in values_of(entry)}:
            return True
    return False


def reach_problem(policy: ToolPolicy, host: str) -> str | None:
    if may_reach(policy, host):
        return None
    if not policy.hosts:
        return f"allow no network use, so not {shown(host)}"
    if PUBLIC_WEB in policy.hosts and not is_public_web_host(host):
        return f"refuse {shown(host)}: {web_pages.NOT_PUBLIC}"
    return f"allow reaching only {listed(policy.hosts)}, not {shown(host)}"


def address_argument_problem(policy: ToolPolicy, value) -> str | None:
    try:
        host = web_host.host_of(value)
    except web_host.UnclearAddress as error:
        return f"refuse the address {shown(value)}: {error}"
    if not host:
        return f"refuse {shown(value)}: it isn't a web address"
    return reach_problem(policy, host)


def argument_problem(policy: ToolPolicy, argument: str, kind: str, value) -> str | None:
    if kind == ADDRESS:
        return None if value is None or str(value).strip() == "" else address_argument_problem(policy, value)
    return desktop_argument_problem(policy, kind, value)


def refused_start(name: str) -> str:
    return f"{REFUSED_START} {name}'s {RULES_NAME} "


def refused_text(name: str, problem: str) -> str:
    return f"{refused_start(name)}{problem}."


def refusal(name: str, arguments) -> str | None:
    policy = policy_for(name)
    if policy is None:
        return None
    given = arguments if isinstance(arguments, dict) else {}
    for argument, kind in policy.arguments.items():
        if problem := argument_problem(policy, argument, kind, given.get(argument)):
            log.warning("tool sandbox refused a %s call: %s", name, turn_limits.for_the_log(problem))
            return refused_text(name, problem)
    return None


@contextlib.contextmanager
def confined(name: str):
    token = confined_tools.set((*confined_tools.get(), str(name)))
    try:
        yield
    finally:
        confined_tools.reset(token)


def real(path: str) -> str:
    return os.path.realpath(path)


@functools.cache
def python_folders() -> frozenset[str]:
    folders = {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix,
               *(sysconfig.get_paths().get(key, "") for key in ("stdlib", "platstdlib", "purelib", "platlib"))}
    with contextlib.suppress(AttributeError):
        folders.update(site.getsitepackages())
    with contextlib.suppress(AttributeError):
        folders.add(site.getusersitepackages())
    return frozenset(real(folder) for folder in folders if folder)


@functools.lru_cache(maxsize=IMPORT_PATHS_KEPT)
def folders_on(search_path: tuple) -> frozenset[str]:
    return frozenset(real(entry or os.curdir) for entry in search_path if isinstance(entry, str))


def import_folders() -> frozenset[str]:
    return folders_on(tuple(sys.path))


@functools.cache
def system_data_folders() -> frozenset[str]:
    return frozenset(real(folder) for folder in (*SYSTEM_DATA, *zoneinfo.TZPATH))


def is_code_file(path: str) -> bool:
    return path.endswith(CODE_SUFFIXES) or is_cached_code(path)


def is_cached_code(path: str) -> bool:
    return posixpath.basename(posixpath.dirname(path)) == CACHE_FOLDER


def is_inside_any(path: str, folders) -> bool:
    return any(is_at_or_inside(path, folder) for folder in folders)


def is_python_at_work(path: str, kind: str, event: str) -> bool:
    if kind == WRITE:
        return is_cached_code(path) and is_inside_any(path, python_folders() | import_folders())
    if is_inside_any(path, python_folders()):
        return True
    return is_inside_any(path, import_folders()) and (event in LISTING_EVENTS or is_code_file(path))


def log_files() -> list[str]:
    loggers = [logging.getLogger(), *(logger for logger in logging.Logger.manager.loggerDict.values()
                                      if isinstance(logger, logging.Logger))]
    return [real(handler.baseFilename) for logger in loggers for handler in logger.handlers
            if isinstance(handler, logging.FileHandler)]


def is_a_log_file(path: str) -> bool:
    return any(path == file or path.startswith(file + ".") for file in log_files())


def is_always_allowed(path: str, kind: str, event: str) -> bool:
    if kind == READ and is_inside_any(path, system_data_folders()):
        return True
    return is_python_at_work(path, kind, event) or (kind == WRITE and is_a_log_file(path))


def local_root(value: str) -> str:
    placed = os.path.join(real(os.path.dirname(value) or os.curdir), os.path.basename(value))
    return real(placed) if os.path.isdir(placed) else placed


def local_roots(entries) -> list[str]:
    return [local_root(value) for entry in entries for value in values_of(entry)]


def makes_a_parent_of(path: str, roots: list[str], event: str) -> bool:
    return event == "os.mkdir" and any(is_at_or_inside(root, path) for root in roots)


def file_problem(policy: ToolPolicy, path: str, kind: str, event: str) -> str | None:
    entries = policy.reads + policy.writes if kind == READ else policy.writes
    roots = local_roots(entries)
    if is_inside_any(path, roots) or makes_a_parent_of(path, roots, event):
        return None
    return files_rule(kind, entries, path)


def program_problem(policy: ToolPolicy, program: str) -> str | None:
    name = posixpath.basename(program)
    if name in policy.programs:
        return None
    if not policy.programs:
        return f"allow starting no programs, so not {shown(name)}"
    return f"allow starting only {listed(policy.programs)}, not {shown(name)}"


def folder_of_descriptor(descriptor: int) -> str:
    return os.readlink(f"/proc/self/fd/{descriptor}")


def plain_path(value, folder_descriptor=None) -> str | None:
    if isinstance(value, int):
        return folder_of_descriptor(value) if value >= 0 else None
    if value is None:
        return os.curdir
    text = os.fsdecode(os.fspath(value))
    if isinstance(folder_descriptor, int) and folder_descriptor not in NO_DIRECTORY_FD and not posixpath.isabs(text):
        return posixpath.join(folder_of_descriptor(folder_descriptor), text)
    return text


def database_path(value) -> str | None:
    text = os.fsdecode(os.fspath(value)) if value is not None else ""
    if text in IN_MEMORY_DATABASES:
        return None
    if text.startswith(SQLITE_URI_START):
        return urllib.parse.unquote(urllib.parse.urlsplit(text).path) or None
    return text


def is_opened_for_writing(mode, flags) -> bool:
    if isinstance(mode, str):
        return bool(WRITING_MODES & set(mode))
    return bool(int(flags or 0) & OPEN_FOR_WRITING)


def touched_paths(event: str, arguments: tuple) -> tuple[str, list[str]]:
    if event == "open":
        path, mode, flags = (*arguments, None, None, None)[:3]
        kind = WRITE if is_opened_for_writing(mode, flags) else READ
        return kind, [] if isinstance(path, int) else [plain_path(path)]
    kind, positions, descriptors = FILE_EVENTS[event]
    if event == "sqlite3.connect":
        return kind, [database_path(arguments[0])]
    if event in ("os.truncate", "os.chmod", "os.chown", "os.utime") and isinstance(arguments[0], int):
        return kind, []
    folders = [arguments[index] if index < len(arguments) else None for index in descriptors]
    paired = [(arguments[position], folders[number] if number < len(folders) else None)
              for number, position in enumerate(positions)]
    return kind, [plain_path(value, folder) for value, folder in paired]


def files_problem(policy: ToolPolicy, event: str, arguments: tuple) -> str | None:
    kind, paths = touched_paths(event, arguments)
    for path in paths:
        if path is None:
            continue
        found = real(path)
        if is_always_allowed(found, kind, event):
            continue
        if problem := file_problem(policy, found, kind, event):
            return problem
    return None


def looked_up_host(value) -> str:
    text = value.decode("ascii", errors="replace") if isinstance(value, (bytes, bytearray)) else str(value or "")
    return text.strip()


def is_an_ip_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]").split("%")[0])
    except ValueError:
        return False
    return True


def lookup_problem(policy: ToolPolicy, value) -> str | None:
    host = looked_up_host(value)
    if not host:
        return None
    try:
        plain = web_host.canonical_host(host)
    except web_host.UnclearAddress:
        plain = host
    return reach_problem(policy, plain)


def socket_problem(policy: ToolPolicy, address) -> str | None:
    if isinstance(address, (str, bytes, bytearray)):
        path = os.fsdecode(address)
        if path.startswith(ABSTRACT_SOCKET_START):
            return f"refuse the local socket {shown(path)}"
        return files_problem(policy, "open", (path, "w", None)) if path else None
    if not isinstance(address, tuple) or not address:
        return None
    host = looked_up_host(address[0])
    return None if is_an_ip_address(host) else lookup_problem(policy, host)


def started_program(event: str, arguments: tuple) -> str:
    if event == "os.system":
        return SHELL_PROGRAM
    path_at, words_at = PROGRAM_EVENTS[event]
    program = arguments[path_at] if path_at < len(arguments) else None
    if program is None and words_at is not None:
        words = arguments[words_at]
        program = words.split()[0] if isinstance(words, str) and words.split() else (list(words or [""]) or [""])[0]
    return os.fsdecode(os.fspath(program)) if program is not None else ""


def event_problem(policy: ToolPolicy, event: str, arguments: tuple) -> str | None:
    if event in LOOKUP_EVENTS:
        return lookup_problem(policy, arguments[0] if arguments else None)
    if event in SOCKET_EVENTS:
        return socket_problem(policy, arguments[1] if len(arguments) > 1 else None)
    if event in PROGRAM_EVENTS or event == "os.system":
        return program_problem(policy, started_program(event, arguments))
    return files_problem(policy, event, arguments)


def first_refusal(names: tuple[str, ...], event: str, arguments: tuple) -> str | None:
    for name in names:
        policy = policy_for(name)
        if policy is None:
            continue
        if problem := event_problem(policy, event, arguments):
            return refused_text(name, problem)
    return None


def watch(event: str, arguments: tuple) -> None:
    if event not in WATCHED_EVENTS:
        return
    if event == LINE_OPENED:
        turn_trace.line_opened(arguments[0])
    names = confined_tools.get()
    if not names or getattr(inside_the_watch, "busy", False):
        return
    inside_the_watch.busy = True
    try:
        refused = checked_refusal(names, event, arguments)
        if refused:
            log.warning("tool sandbox: %s", refused)
    finally:
        inside_the_watch.busy = False
    if refused:
        raise ToolRefused(refused)


def checked_refusal(names: tuple[str, ...], event: str, arguments: tuple) -> str | None:
    try:
        return first_refusal(names, event, arguments)
    except (OSError, ValueError, TypeError, IndexError) as error:
        return refused_text(names[-1], f"refuse what couldn't be checked ({event}: {type(error).__name__})")


def install() -> None:
    if installed.is_set():
        return
    sys.addaudithook(watch)
    installed.set()


def run_confined(name: str, work, when_refused):
    try:
        with confined(name):
            return work()
    except ToolRefused as refused:
        return when_refused(str(refused))


PAGE_TITLE = "[Arty](../README.md) / [Docs](README.md)\n\n# What Each Tool May Touch\n\n"
PAGE_INTRO = (
    "Every tool the brain runs has a small written policy: the folders it may read or write, the web addresses it "
    "may reach and the programs it may start. Anything not listed is refused. The policies sit next to the tools "
    "(`POLICIES` in the tool modules, `brain/hub_policies.py` for hub tools) and are checked in two places by "
    "`brain/tool_sandbox.py`, never by the tools themselves:\n\n"
    "- **Before the call runs**, the paths and web addresses named in its arguments are checked. Desktop paths are "
    "worked out the way the desktop tools read them (`~` is the desktop account's home, a relative path is inside "
    "`~/projects`), `..` is folded away, and a path that names another account's home (`~name`), a variable or a "
    "command is refused.\n"
    "- **While it runs**, the brain's own file, network and program use is watched through Python's audit hooks. "
    "Paths are compared after following links, so a link inside an allowed folder can't lead out of it. Name "
    "lookups are checked, so every library connection is covered; a raw socket connected straight to a numeric "
    "address is not.\n\n"
    "The policies only narrow what the older checks allow: the private-folder, home-network and own-app checks "
    "still run as before. Python reading its own code, the system's time zone and certificate files, and the brain "
    "writing its own logs are always allowed. Desktop folders are checked by name in the brain; links on the "
    "desktop itself are followed by the desktop tools' own checks there.\n\n"
    "A [plugin](plugins.md)'s tool gets its policy from the permissions you allowed when it was installed: the code "
    "runner, those web addresses, those folders and nothing else.\n\n"
    "This page is made from the code (`python3 tool_sandbox.py` in `brain/`), and a test fails when it differs.\n\n"
)
TABLE_HEAD = ("## The Policies\n\n| Tool | May read | May write | May reach | May start | Arguments checked |\n"
              "|---|---|---|---|---|---|\n")
PATTERN_NOTE = " (each one without its own policy above)"
DEFAULT_HEAD = ("\n## Tools Still on the Default\n\nThese keep exactly the checks they had before this page existed, "
                "until each gets its own policy:\n\n")


def cell(entries, desktop_entries=()) -> str:
    names = [label_of(entry) for entry in entries] + [f"desktop {label_of(entry)}" for entry in desktop_entries]
    return ", ".join(names) if names else "none"


def arguments_cell(policy: ToolPolicy) -> str:
    return ", ".join(f"`{argument}` ({kind})" for argument, kind in policy.arguments.items()) or "none"


def policy_row(name: str, policy: ToolPolicy) -> str:
    return (f"| `{name}` | {cell(policy.reads, policy.desktop_reads)} | {cell(policy.writes, policy.desktop_writes)} | "
            f"{cell(policy.hosts)} | {cell(policy.programs)} | {arguments_cell(policy)} |\n")


def default_line(name: str) -> str:
    return f"- `{name}`{PATTERN_NOTE if '*' in name else ''}\n"


def policy_page() -> str:
    rows = [policy_row(name, policy) for name, policy in sorted({**explicit_policies(), **hub_policies.SERVER_POLICIES}.items())]
    defaults = "".join(default_line(name) for name in sorted(deliberate_defaults()))
    return PAGE_TITLE + PAGE_INTRO + TABLE_HEAD + "".join(rows) + DEFAULT_HEAD + defaults


install()

if __name__ == "__main__":
    print(policy_page(), end="")
