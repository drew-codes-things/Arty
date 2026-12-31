import re
from pathlib import Path

from process.tools import card_free
from process.tools import command_line


def _words(*names):
    return r"(?<![\w-])(?:" + "|".join(names) + r")(?![\w-])"


_CHANGES_FILES = _words(
    "remove-item", "ri", "del", "erase", "rd", "rmdir", "move-item", "mi", "move", "ren", "rename-item", "rni",
    "clear-content", "clc", "remove-itemproperty", "rp", "set-itemproperty", "sp", "new-itemproperty")
_CHANGES_THE_SYSTEM = "|".join([
    _words("taskkill", "stop-process", "spps", "stop-service", "spsv", "restart-service", "set-service",
           "shutdown", "restart-computer", "stop-computer", "logoff", "format", "diskpart", "format-volume",
           "clear-disk", "initialize-disk", "remove-partition", "bcdedit", "bootrec", "vssadmin", "wbadmin",
           "clear-eventlog", "mountvol", "chkdsk"),
    r"(?<![\w-])sc(?:\.exe)?\s+(?:stop|start|delete|config|create)(?![\w-])",
    r"(?<![\w-])net(?:\.exe)?\s+(?:stop|start|user|localgroup|share|use|accounts)(?![\w-])",
    r"(?<![\w-])cipher\s+/w", r"(?<![\w-])wevtutil\s+cl(?![\w-])",
])
_EDITS_THE_REGISTRY = r"(?<![\w-])(?:reg(?:\.exe)?\s+(?:add|delete|import|load|unload|save|restore|copy)|regedit)(?![\w-])"
_CHANGES_PERMISSIONS_OR_SOFTWARE = "|".join([
    _words("icacls", "takeown", "attrib", "cacls", "set-acl", "set-executionpolicy", "set-mppreference",
           "add-mppreference", "add-windowscapability", "remove-windowscapability", "add-appxpackage",
           "remove-appxpackage", "msiexec"),
    r"(?<![\w-])(?:disable|enable|uninstall)-\w+",
    r"(?<![\w-])install-(?:module|package|packageprovider|windowsfeature|script)(?![\w-])",
    r"(?<![\w-])winget\s+(?:install|uninstall|upgrade|import|source)(?![\w-])",
    r"(?<![\w-])choco(?:latey)?\s+(?:install|uninstall|upgrade|source)(?![\w-])",
    r"(?<![\w-])scoop\s+(?:install|uninstall|update)(?![\w-])",
])
_RUNS_CODE_OR_REACHES_OUT = "|".join([
    _words("invoke-expression", "iex", "invoke-command", "icm", "new-pssession", "enter-pssession", "runas", "mshta",
           "rundll32", "regsvr32", "certutil", "bitsadmin", "wmic", "cscript", "wscript", "installutil", "schtasks",
           "register-scheduledtask", "new-scheduledtask", "set-scheduledtask", "unregister-scheduledtask",
           "netsh", "new-netfirewallrule", "remove-netfirewallrule", "set-dnsclientserveraddress", "start-bitstransfer"),
    r"(?<![\w-])set-netfirewall\w*",
    r"(?<![\w-])route\s+(?:add|delete|change)(?![\w-])",
    r"start-process[^|;]*-verb\s+runas",
    r"(?<!\S)-enc(?:odedcommand)?(?![\w-])",
    r"(?<!\S)-executionpolicy(?![\w-])",
])
_DOWNLOADS_A_FILE = "|".join([
    r"(?<![\w-])(?:invoke-webrequest|iwr|curl(?:\.exe)?|wget)(?![\w-])[^|;]*\s-(?:outfile|out-file|output|o)(?![\w-])",
    r"\.download(?:file|string)\s*\(",
])
_WRITES_INTO_SYSTEM_FOLDERS = (
    r"(?:>>?|(?<![\w-])(?:out-file|set-content|add-content|copy-item|move-item|new-item))"
    r"\s*['\"]?[a-z]:[\\/](?:windows|program files(?: \(x86\))?|programdata)")

RISKY = re.compile("|".join([
    _CHANGES_FILES, _CHANGES_THE_SYSTEM, _EDITS_THE_REGISTRY, _CHANGES_PERMISSIONS_OR_SOFTWARE,
    _RUNS_CODE_OR_REACHES_OUT, _DOWNLOADS_A_FILE, _WRITES_INTO_SYSTEM_FOLDERS]), re.I)

SECRET_COMMANDS = re.compile(
    r"\bcmdkey\b|\bvaultcmd\b|\bget-credential\b|\bconvertfrom-securestring\b|-asplaintext|\bmimikatz\b"
    r"|\breg(?:\.exe)?\s+save\s+hk\w+[\\/](?:sam|security|system)\b"
    r"|[\\/]microsoft[\\/](?:credentials|protect|vault)\b|[\\/]gnupg\b"
    r"|[\\/]google[\\/]chrome[\\/]user data|[\\/]microsoft[\\/]edge[\\/]user data|[\\/]mozilla[\\/]firefox"
    r"|[\\/]bravesoftware|[\\/]1password|[\\/]bitwarden|[\\/]keepass|[\\/]github cli|\.aws\b", re.I)

DRIVES_INPUT = re.compile(
    r"\b(?:SendKeys|SendInput|keybd_event|mouse_event|SetCursorPos|AutoHotkey|nircmd|UIAutomation\w*)\b", re.I)

SECRET_APPS = re.compile(
    r"credential manager|windows security|user account control|windows hello|\bconsent\b|credwiz|secpol|netplwiz"
    r"|sign-?in options", re.I)


def secret_paths(home):
    roaming = Path(home) / "AppData" / "Roaming"
    local = Path(home) / "AppData" / "Local"
    return [
        roaming / "Microsoft" / "Credentials", roaming / "Microsoft" / "Protect", roaming / "Microsoft" / "Vault",
        local / "Microsoft" / "Credentials", local / "Microsoft" / "Vault",
        roaming / "gnupg", roaming / "Mozilla", roaming / "1Password", roaming / "Bitwarden", roaming / "KeePass",
        roaming / "GitHub CLI",
        local / "Google" / "Chrome", local / "Microsoft" / "Edge", local / "BraveSoftware", local / "Chromium",
        local / "1Password",
    ]


CALLS_CODE = re.compile(r"::|\bio\.", re.I)
LISTS_WITH_GIT = frozenset({"ls-files", "ls-tree", "--name-only", "--name-status"})
_LISTS = frozenset({"get-childitem", "gci", "dir", "ls", "get-item", "gi", "resolve-path", "rvpa", "convert-path", "cvpa", "tree",
                    "fd"})
_LISTS_WHEN_RECURSIVE = frozenset({"where", "for", "forfiles"})
_COPIES = frozenset({"copy-item", "cpi", "copy", "cp", "xcopy", "robocopy", "tar", "7z", "zip", "rsync", "scp", "rclone",
                     "compress-archive"})
_PACKS_FOLDERS = frozenset({"compress-archive", "tar", "7z", "zip"})
_ONLY_TALKS = frozenset({"echo", "write-output", "write-host", "get-help", "help", "man", "get-command", "gcm", "get-alias", "gal",
                         "git", "npm", "where"})
_SHAPES_A_LISTING = frozenset({
    "select-object", "select", "sort-object", "sort", "measure-object", "measure", "where-object", "where", "?", "group-object",
    "group", "format-table", "ft", "format-list", "fl", "format-wide", "fw", "out-string", "out-host", "out-null", "more",
    "convertto-json", "convertto-csv", "get-unique", "gu"})
_CALLS_A_BLOCK = frozenset({"%", "foreach-object", "foreach"})
_ASKS_NOTHING_OF_A_LISTING = frozenset({
    "echo", "write-output", "write-host", "get-date", "get-location", "gl", "pwd", "test-path", "git", "clear", "cls", "hostname",
    "whoami", "cd", "chdir", "sl", "set-location", "pushd", "push-location", "popd", "pop-location"})
_RECURSES = re.compile(r"^-(?:r(?:e(?:c(?:u(?:r(?:se?)?)?)?)?)?|s|dep(?:th?)?)(?::.*)?$", re.I)
_RECURSIVE_SWITCHES = frozenset({"s", "e", "r", "mir"})
_WALKS_IN_CODE = re.compile(r"fromdirectory|getdirector|getfile|enumerate|copyhere|copydirectory", re.I)
_SWITCH = re.compile(r"^/[A-Za-z]+(?::\S*)?$")
_NAMED_OPERAND = re.compile(r"^-[A-Za-z]+:(.+)$")
_BETWEEN_OPERANDS = re.compile(r"[,;'\"()@]+")
_PROPERTY = (r"(?:name|fullname|length|count|extension|basename|directory|directoryname|mode|attributes|psiscontainer|exists"
             r"|lastwritetime|lastaccesstime|creationtime)")
_LISTED_VALUE = re.compile(rf"^(?:\$\w+)?(?:\.?{_PROPERTY})?$", re.I)
_SHAPES_A_VALUE = re.compile(rf"^\{{*(?:-[a-z]+|-?[\d.]+(?:[kmgtp]b)?|\$(?:true|false|null)|(?:\$_)?\.?{_PROPERTY}|\$_)?\}}*$", re.I)
_VARIABLE, _GIVES_A_VALUE = re.compile(r"^\$\w+$"), frozenset({"=", "+=", "in"})
_FINDS_IN_FILES = re.compile(r"^/[fgd]", re.I)


def program(text):
    return text.lower().rsplit("/", 1)[-1].removesuffix(".exe").lstrip("{@")


def recurses(words):
    return any(_RECURSES.match(word) or (word.startswith("/") and _RECURSIVE_SWITCHES & set(word.lower().split("/")))
               for word in words)


def operands(words):
    found = []
    for word in words:
        named = _NAMED_OPERAND.match(word)
        if named:
            word = named.group(1)
        elif word.startswith(("-", "$_")) or _SWITCH.match(word):
            continue
        found.extend([word, *filter(None, _BETWEEN_OPERANDS.split(word))])
    return list(dict.fromkeys(found))


def listed(words):
    for position, word in enumerate(words):
        name, rest = program(word.rpartition("=")[2]), words[position + 1:]
        if name in _LISTS or (name in _LISTS_WHEN_RECURSIVE and recurses(rest)):
            return operands(rest)
    return None


def goes_deeper(words):
    names = set(map(program, words))
    lists_what_was_listed = listed(words) is not None and any(word.startswith("$") for word in words[1:])
    return (recurses(words) or lists_what_was_listed or bool(names & _PACKS_FOLDERS) or "fd" in names
            or any(map(_WALKS_IN_CODE.search, words)))


def copied_later(words):
    if not words or program(words[0]) in _ONLY_TALKS:
        return []
    split = [piece for word in words[1:] for piece in _BETWEEN_OPERANDS.split(word) if piece]
    position = next((index for index, word in enumerate(split) if program(word) in _COPIES), len(split))
    return operands(split[position + 1:])


def only_lists(words):
    if not words:
        return True
    text, rest = words[0].text.rpartition("=")[2], words[1:]
    name = program(text)
    if rest and _VARIABLE.match(name) and rest[0].text in _GIVES_A_VALUE:
        return only_lists(rest[1:])
    if name in _LISTS or name in _ASKS_NOTHING_OF_A_LISTING:
        return True
    if name == "findstr":
        return not any(_FINDS_IN_FILES.match(word.text) for word in rest)
    if name in _SHAPES_A_LISTING and not any("{" in word.text for word in rest):
        return True
    if name in _SHAPES_A_LISTING | _CALLS_A_BLOCK:
        return all(word.quoted or _SHAPES_A_VALUE.match(word.text) for word in rest)
    return bool(_LISTED_VALUE.match(text)) and all(word.quoted or _SHAPES_A_VALUE.match(word.text) for word in rest)


def opens_no_file(words):
    searches_files = bool(words) and program(words[0].text) == "findstr" and sum(not word.text.startswith("/") for word in words[1:]) > 1
    return only_lists(words) and not searches_files


def shapes_by_pattern(words):
    return bool(words) and program(words[0].text) in _SHAPES_A_LISTING and any(sign in word.text for word in words[1:] for sign in "*?")


_VARIABLE_DRIVE = re.compile(r"(?:^|:)(?:env|variable):", re.I)
_SETTINGS_WITH_KEYS = {"git": {"config", "remote"}, "npm": {"config", "c"}, "pnpm": {"config", "c"}, "yarn": {"config"},
                       "pip": {"config"}, "pip3": {"config"}}


def shows_keys_or_variables(each):
    if any(_VARIABLE_DRIVE.search(word.text) for word in each.words):
        return True
    words = [word.text for word in each.run[1:]]
    return bool(_SETTINGS_WITH_KEYS.get(each.name, set()) & set(words)) and card_free.judge(each.name, words) == card_free.CARD


_RUNS_OTHER_TEXT = command_line.SHELLS | {"cmd", "powershell", "pwsh", "wsl", "forfiles", "for", "foreach", "foreach-object"}
_RUNS_A_FILE_HERE = frozenset({".", "source"})


def hands_on_code(each):
    names = [program(word.text) for word in each.words]
    if _RUNS_OTHER_TEXT & set(names) or _RUNS_A_FILE_HERE & set(names[:1]):
        return True
    return not command_line.runs_only_a_named_script(each.run)
