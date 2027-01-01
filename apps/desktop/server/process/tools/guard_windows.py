import os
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


_LEAVES_THE_DRIVES = re.compile(r"(?:^|[^\w.:/\\~*?)\]}%$-]|(?<!http)(?<!https):)(?:[\\/]{2,}(?=[^\\/])|[\\/]\?\?[\\/])", re.I)
_DRIVE_IN_A_PATH = re.compile(r"(?<![\w.])([a-z]:)(?=[\\/])", re.I)
_USUAL_SYSTEM_DRIVE = "C:"
_READS_STREAMS = frozenset({"get-content", "gc", "type", "cat", "get-item", "gi"})
_NAMES_A_STREAM = re.compile(r"-s(?:t(?:r(?:e(?:am?)?)?)?)?(?::.*)?", re.I)
_STREAM = re.compile(r":[^/\\]*")
_DRIVE_LETTER = re.compile(r"^[a-z]:", re.I)
_DEVICE = re.compile(r"(?:^|[/:])(?:con|prn|aux|nul|com\d|lpt\d|conin\$|conout\$)(?:[.:][^/]*)?$", re.I)


def _is_another_drive(drive, known_places):
    known = filter(None, map(_DRIVE_LETTER.match, map(str, known_places)))
    return drive.casefold() not in {each.casefold() for each in (os.environ.get("SystemDrive", _USUAL_SYSTEM_DRIVE), *(own[0] for own in known))}


def leaves_the_drives(text, *known_places):
    return bool(_LEAVES_THE_DRIVES.search(text)) or any(_is_another_drive(drive, known_places) for drive in _DRIVE_IN_A_PATH.findall(text))


_SAYS_PLAIN_WORDS = re.compile(r"(?:^|(?<=[;\n&]))[ \t]*(?:echo|write-output|write-host)[ \t][\w \t.,:/\\-]*(?=[;\n]|&&|\|\||$)", re.I)
_MAY_HOLD_A_LINE = re.compile(r"[\"'`(){}$@#<>]")


def _without_drives(said):
    return _DRIVE_IN_A_PATH.sub("", said[0])


def without_drives_only_said(command):
    return command if _MAY_HOLD_A_LINE.search(command) else _SAYS_PLAIN_WORDS.sub(_without_drives, command)


def is_off_the_drives(path):
    return path[:2].replace("\\", "/") == "//"


def without_parameter(word):
    named = _NAMED_OPERAND.match(word)
    return named.group(1) if named else word


def without_streams(path):
    drive = _DRIVE_LETTER.match(path)
    start = drive.end() if drive else 0
    return path[:start] + _STREAM.sub("", path[start:])


_VARIABLE_DRIVE = re.compile(r"(?:^|:)(?:env|variable):", re.I)
_SETTINGS_WITH_KEYS = {"git": {"config", "remote"}, "npm": {"config", "c"}, "pnpm": {"config", "c"}, "yarn": {"config"},
                       "pip": {"config"}, "pip3": {"config"}}


def shows_keys_or_variables(each):
    if any(_VARIABLE_DRIVE.search(word.text) for word in each.words):
        return True
    name, words = card_free.program_name(each.name), [word.text for word in each.run[1:]]
    return bool(_SETTINGS_WITH_KEYS.get(name, set()) & set(words)) and card_free.judge(name, words) == card_free.CARD


_READS_FILES = frozenset({"get-content", "gc", "select-string", "sls", "findstr", "get-process", "gps", "get-service", "gsv",
                          "convertfrom-json", "convertfrom-csv"})
_CHANGES_THE_FOLDER = frozenset({"cd", "chdir", "sl", "set-location", "pushd", "push-location", "popd", "pop-location"})
_ONLY_READS = (_LISTS | _SHAPES_A_LISTING | _ASKS_NOTHING_OF_A_LISTING | _READS_FILES) - _CHANGES_THE_FOLDER - {"git"}


_READS_THE_SYSTEM = frozenset({
    "get-process", "gps", "get-service", "gsv", "get-host", "get-computerinfo", "get-hotfix", "get-volume", "get-disk", "get-physicaldisk",
    "get-partition", "get-psdrive", "gdr", "get-netipaddress", "get-netipconfiguration", "get-netadapter", "get-nettcpconnection", "get-module",
    "gmo", "get-culture", "get-uiculture", "get-timezone", "get-random", "get-uptime", "get-winevent", "get-eventlog", "get-filehash", "get-acl",
    "get-package", "get-appxpackage", "get-executionpolicy", "get-member", "gm", "get-verb", "test-connection", "test-netconnection",
    "resolve-dnsname", "split-path", "join-path", "compare-object", "compare", "format-hex", "fhx", "start-sleep", "systeminfo", "tasklist",
    "tracert", "driverquery", "getmac", "clear-host", "import-csv", "ipcsv", "ver", "fc", "comp", "get-itemproperty", "gp"})
_OPENS_PLACES = _LISTS | frozenset({
    "get-content", "gc", "type", "more", "sort", "fc", "comp", "compare-object", "compare", "format-hex", "fhx", "get-filehash", "get-acl", "test-path",
    "import-csv", "ipcsv", "get-itemproperty", "gp"})
_READS_THE_REGISTRY = re.compile(r"(?:^|[/ ])hk\w+:", re.I)
_ASKS_PLAINLY = {
    "ipconfig": re.compile(r"(?:/all|/displaydns)?", re.I), "arp": re.compile(r"-a", re.I), "sort": re.compile(r"[^/]*"),
    "md": re.compile(r"[^\s-]\S*"),
    **dict.fromkeys(("get-ciminstance", "gcim"), re.compile(r"(?:-classname )?(?:win32|cim)_(?!environment)\w+(?: -property [\w,]+)?", re.I)),
    **dict.fromkeys(("invoke-webrequest", "iwr", "invoke-restmethod", "irm"),
                    re.compile(r"(?:-uri )?https?://[^\s?]+(?: -usebasicparsing| -method (?:get|head))*", re.I)),
    "new-item": re.compile(r"(?:-itemtype (?:directory|file) )?[^\s-]\S*", re.I),
    **dict.fromkeys(("winget", "choco", "scoop"), re.compile(r"(?:list|search|show|info|status)(?: [\w.-]+)*", re.I))}
_KNOWN = ((_ONLY_READS | _ONLY_TALKS | _READS_THE_SYSTEM | _ASKS_NOTHING_OF_A_LISTING | _CHANGES_THE_FOLDER) - {"git", "npm", "fd"})
_SYSTEM_PROGRAM = re.compile(r"c:/(?:(?:nodejs|windows|windows/system32|windows/system32/windowspowershell/v1\.0)/[^/]+"
                             r"|program files(?: \(x86\))?/(?!(?:.*/)?(?:\.\.|te?mp)/).+)", re.I)


def reads_plainly(name, words, folders):
    if name in ("get-itemproperty", "gp") and any(map(_READS_THE_REGISTRY.search, [*folders, *words])):
        return False
    if name in _ASKS_PLAINLY:
        return bool(_ASKS_PLAINLY[name].fullmatch(" ".join(words)))
    return True if name in _KNOWN else None


_FINDSTR_READS = re.compile(r"[-/][a-z]*([fgd]):(.*)", re.I)
_LIST_OF_FILES = "f"


def _is_no_plain_place(place, known_places):
    drive = _DRIVE_LETTER.match(place)
    return ":" in _DRIVE_LETTER.sub("", place) or bool(_DEVICE.search(place)) or (drive is not None and _is_another_drive(drive[0], known_places))


def _findstr_reads_unseen_files(words, known_places):
    read = filter(None, map(_FINDSTR_READS.fullmatch, words))
    return any(each[1].lower() == _LIST_OF_FILES or any(_is_no_plain_place(place, known_places) for place in each[2].split(";")) for each in read)


def names_more_than_a_file(name, words, *known_places):
    if name == "findstr" and _findstr_reads_unseen_files(words, known_places):
        return True
    if name in _READS_STREAMS and any(map(_NAMES_A_STREAM.fullmatch, words)):
        return True
    if name not in _OPENS_PLACES | _CHANGES_THE_FOLDER and not card_free.shows_a_named_file(name, words):
        return False
    texts = card_free.searched_texts(name, words)
    places = operands([word for word in words if word not in texts])
    return any(_is_no_plain_place(place, known_places) for place in places)


def is_in_a_system_folder(program):
    return bool(_SYSTEM_PROGRAM.fullmatch(program))


def only_reads(name, words):
    return name in _ONLY_READS or card_free.only_reads(name, words)


def _hands_on_a_package_manager(names):
    return not card_free.PACKAGE_MANAGERS.isdisjoint(names[1:]) and names[0] not in _ONLY_READS | _ONLY_TALKS


_RUNS_OTHER_TEXT = command_line.SHELLS | {"cmd", "powershell", "pwsh", "wsl", "forfiles", "for", "foreach", "foreach-object"}
_RUNS_A_FILE_HERE = frozenset({".", "source"})


def hands_on_code(each):
    names = [card_free.program_name(program(word.text)) for word in each.words]
    if _RUNS_OTHER_TEXT & set(names) or _RUNS_A_FILE_HERE & set(names[:1]) or _hands_on_a_package_manager(names):
        return True
    run = [command_line.plain_word(card_free.program_name(each.name)), *each.run[1:]] if each.run else []
    return not command_line.runs_only_a_named_script(run)
