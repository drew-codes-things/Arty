import ipaddress
import itertools
import re
import unicodedata

import outside_commands
import policy
import web_host

EXPANSION = re.compile(r"\$\((?P<run>[^()`]*)\)|`(?P<run_too>[^`]*)`|\$\{[^{}]*\}|\$\w+|%\w+%")
STAND_IN = "\u02e3"
MOST_NESTED_EXPANSIONS = 20
UNREADABLE = "\ufffd"
JOINED_LINES = re.compile(r"\\\r?\n")
JOINED_WINDOWS_LINES = re.compile(r"[`^]\r?\n")
QUOTED = r"\\.|'[^']*'|\"(?:\\.|[^\"\\])*+\""
IN_QUOTES = re.compile(QUOTED, re.DOTALL)
BRACED = re.compile(QUOTED + r"|\{(?P<listed>[^\s{}]*+)\}", re.DOTALL)
BREAKS_A_WORD = re.compile(r"[\s;&|(){}=,<>]")
HELD = "\ue000"
FILLED_IN = re.compile(r"(?<=[\w.-])\{\}|\{\}(?=[\w.-])")
UNCLEAR_PROGRAM = re.compile(r"[$*?\[\]^`" + STAND_IN + "]")
TESTS = frozenset({"[", "[["})
SPLITTERS = re.compile(r"[\"'\\]")
COMMAND_END = re.compile(r"&&|\|\||[;&|\n\r(){}]")
WORD_END = re.compile(r"[\s=,<>\[\]]+")
SCHEME = re.compile(r"(?<![a-z0-9+.-])[a-z0-9+.-]+:/+", re.IGNORECASE)
LOCAL_SCHEME = re.compile(r"file:/", re.IGNORECASE)
SOCKET_FILE = re.compile(r"/dev/(?:tcp|udp)/", re.IGNORECASE)
SHARED_FOLDER = re.compile(r"(?<![\w:\\/])(?:\\\\|//)[\w.-]+[\\/][\w$]")
SIGNED_IN_ADDRESS = re.compile(r"[^\s@/]*@(?P<host>[^\s@/:]+)")
PACKAGE_VERSION = re.compile(r"v?\d+(?:\.\d+){0,2}(?:[-+][\w.]+)?")
DOTTED = re.compile(r"[\w-]+(?:\.[\w-]+)+\.?")
TOP_LEVEL = re.compile(r"[^\W\d_]{2,}|xn--[a-z0-9-]+", re.IGNORECASE)
PATH_START = re.compile(r"(?:/|~|\.{1,2}(?:/|$))")
LINE_OR_TEST = re.compile(r":(?:\d+(?::\d+)*:?$|:)")
SMALL_NUMBER = re.compile(r"\d{1,3}")
MODULE_OPTION = "-m"
LOCAL_HOSTS = frozenset({"localhost", "0.0.0.0", "ip6-localhost"})
LOCAL_ENDINGS = policy.FILE_NAME_ENDINGS | frozenset({
    "service", "socket", "timer", "target", "mount", "slice", "server", "so", "conf", "in", "sh", "bash", "zsh", "rs", "go", "rb",
    "pl", "swift", "dart", "lua", "vue", "scss", "sass", "less", "patch", "diff", "orig", "local", "sample", "template",
    "dockerfile", "gradle", "properties", "plist", "desktop", "db", "sqlite", "sqlite3", "parquet", "bin", "img", "iso",
    "xz", "bz2", "zst", "whl", "egg", "jar", "class", "o", "a", "cs", "fs", "ex", "exs", "erl", "hs", "ml", "r", "m", "mm", "ogg",
    "flac", "m4a", "webm", "avi", "srt", "vtt", "ttf", "otf", "woff", "woff2", "ico", "bmp", "tiff", "rtf", "epub", "tex", "bib",
    "rst", "adoc", "pyi", "pyc", "spec", "min", "map", "mod", "sum", "pem", "crt", "key", "pub", "gitignore"})
ONLY_READ_FILES = frozenset({
    "ls", "cat", "tac", "head", "tail", "grep", "egrep", "fgrep", "zgrep", "rgrep", "rg", "wc", "sort", "uniq", "cut", "tr", "nl",
    "diff", "cmp", "comm", "join", "paste", "column", "fold", "fmt", "file", "stat", "tree", "du", "df", "pwd", "echo", "printf",
    "cd", "pushd", "popd", "mkdir", "touch", "realpath", "readlink", "basename", "dirname", "md5sum", "sha1sum", "sha256sum",
    "sha512sum", "jq", "date", "whoami", "id", "uptime", "free", "ps", "uname", "which", "type", "true", "false", "test", "[",
    "sleep", "strings", "xxd", "od", "hexdump"})
GOES_OUT = outside_commands.FETCHING_PROGRAMS | frozenset({
    "host", "ping", "ping4", "ping6", "fping", "hping3", "arping", "traceroute", "traceroute6", "tracepath", "mtr", "nmap",
    "resolvectl", "systemd-resolve", "getent", "avahi-resolve", "delv", "kdig", "rdap", "rsync", "finger", "rpcinfo", "smbclient",
    "nbtscan", "ssh-keyscan", "ab", "wrk", "test-netconnection", "resolve-dnsname", "tracert", "pathping"})
RECORD_TYPES = frozenset({"a", "aaaa", "any", "caa", "cname", "mx", "ns", "ptr", "soa", "srv", "txt"})
PACKAGE_PROGRAMS = frozenset({"npm", "pnpm", "yarn", "pip", "pip3", "pipx", "snap", "flatpak", "brew", "cargo", "gem", "go", "winget", "choco"})
ASKS_A_PACKAGE_SITE = frozenset({"view", "info", "show", "search", "find", "index", "list", "outdated", "remote-info", "add", "get", "install"})
FED_BY_WHAT_CAME_BEFORE = frozenset({"xargs", "parallel"})
SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish", "powershell", "pwsh", "cmd"})
READS_ITS_ORDERS = SHELLS | {"python", "python3", "perl", "ruby", "node", "php", "lua"}
RUNS_ANOTHER_PROGRAM = frozenset(outside_commands.WRAPPER_VALUED_OPTIONS) | {
    "su", "runuser", "script", "strace", "ltrace", "systemd-run", "unshare", "nsenter", "numactl", "xvfb-run", "dbus-run-session",
    "torsocks", "proxychains", "proxychains4", "firejail", "bwrap", "fakeroot", "entr", "hyperfine", "caffeinate", "start", "call"}
RUNS_WHAT_IT_FINDS = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
TELLS_ABOUT_ITSELF = outside_commands.LOCAL_ONLY_ARGUMENTS | {"-V", "-v", "-h"}
GIT_ONLY_RECORDS = frozenset({"add", "commit", "tag", "log", "show", "diff", "grep", "stash", "notes", "branch", "checkout", "switch", "merge"})
GIT_WITH_AN_ADDRESS = outside_commands.GIT_FETCHING_COMMANDS | {"push", "archive", "remote", "submodule"}


def addresses_in(command) -> list[str]:
    return list(dict.fromkeys(found for text in readings(command) for found in addresses_in_text(text)))


def readings(command) -> list[str]:
    text = JOINED_LINES.sub("", unicodedata.normalize("NFKC", str(command or "")))
    return list(dict.fromkeys(FILLED_IN.sub(STAND_IN, with_brace_lists_apart(reading))
                              for reading in (text, JOINED_WINDOWS_LINES.sub("", text))))


def with_brace_lists_apart(text: str) -> str:
    def apart(found: re.Match) -> str:
        return f" {found['listed'].replace(',', ' ')} " if "," in (found["listed"] or "") else found.group(0)
    return BRACED.sub(apart, text)


def addresses_in_text(whole: str) -> list[str]:
    text = with_expansions_apart(whole)
    shared = [found.group(0) for found in SHARED_FOLDER.finditer(text)]
    parts = parts_of(text)
    unreadable = [UNREADABLE] if holds_what_cannot_be_read(text, parts) else []
    if all(only_reads_files(words) for words in parts):
        return shared + unreadable + [word for words in parts for word in pieces(words) if SOCKET_FILE.search(word)]
    return shared + unreadable + [found for words in parts for found in addresses_in_part(words)]


def parts_of(text: str) -> list[list[str]]:
    return [words for part in COMMAND_END.split(SPLITTERS.sub("", text)) if (words := part.split())]


def asks_a_package_site(command) -> bool:
    return any(programs_in(words) & PACKAGE_PROGRAMS and ASKS_A_PACKAGE_SITE & set(words)
               for text in readings(command) for words in parts_of(with_expansions_apart(text)))


def with_expansions_apart(text: str) -> str:
    for _ in range(MOST_NESTED_EXPANSIONS):
        run = [inside for found in EXPANSION.finditer(text) if (inside := found["run"] or found["run_too"])]
        shorter = "\n".join([EXPANSION.sub(STAND_IN, text), *run])
        if shorter == text:
            break
        text = shorter
    return text


def with_quotes_held_together(text: str) -> str:
    return IN_QUOTES.sub(lambda found: BREAKS_A_WORD.sub(HELD, found.group(0)), text)


def holds_what_cannot_be_read(text: str, parts: list[list[str]]) -> bool:
    if EXPANSION.search(text):
        return True
    runs_a_string = any(outside_commands.program_names(word) & RUNS_ANOTHER_PROGRAM for words in parts for word in words)
    whole = parts_of(with_quotes_held_together(text))
    return any(cannot_be_read(words) for words in (*whole, *(parts if runs_a_string else ())))


def cannot_be_read(words: list[str]) -> bool:
    if words[-2:-1] and words[-2] in RUNS_WHAT_IT_FINDS and outside_commands.program_names(words[-1]) & GOES_OUT:
        return True
    start = outside_commands.command_start(words)
    if start >= len(words):
        return waits_for_orders(words)
    if is_an_unclear_program(words[start]):
        return True
    programs, given = outside_commands.program_names(words[start]), words[start + 1:]
    if programs & READS_ITS_ORDERS:
        return waits_for_orders(words[start:])
    if not programs & GOES_OUT:
        return False
    is_fed = any(outside_commands.program_names(word) & FED_BY_WHAT_CAME_BEFORE for word in words[:start])
    names_nothing = all(word.startswith("-") for word in given) and not (given and set(given) <= TELLS_ABOUT_ITSELF)
    return is_fed or names_nothing


def waits_for_orders(words: list[str]) -> bool:
    last = max((index for index, word in enumerate(words) if outside_commands.program_names(word) & READS_ITS_ORDERS), default=None)
    if last is None:
        return False
    options = list(itertools.takewhile(lambda word: word.startswith("-"), words[last + 1:]))
    after = words[last + 1 + len(options):]
    return not set(options) & TELLS_ABOUT_ITSELF and (not after or (after[0].startswith("<") and not after[0].startswith("<<")))


def is_an_unclear_program(program: str) -> bool:
    if "=" in program or HELD in program or program in TESTS:
        return False
    return bool(UNCLEAR_PROGRAM.search(program.rsplit("/", 1)[-1]))


def programs_in(words: list[str]) -> frozenset[str]:
    start = outside_commands.command_start(words)
    return outside_commands.program_names(words[start]) if start < len(words) else frozenset()


def only_reads_files(words: list[str]) -> bool:
    return bool(programs_in(words) & ONLY_READ_FILES)


def pieces(words: list[str]) -> list[str]:
    return [piece for word in words for piece in WORD_END.split(word) if piece]


def addresses_in_part(words: list[str]) -> list[str]:
    start = outside_commands.command_start(words)
    found = addresses_beside_the_program(words, start)
    inner = next((index for index, word in enumerate(words) if index != start and names_a_program_that_goes_out(word)), None)
    if inner is None or only_mentions_programs(words, start):
        return found
    is_run_by_another = "=" not in words[inner] and (inner < start or bool(programs_in(words) & RUNS_ANOTHER_PROGRAM))
    return found + addresses_beside_the_program(words, inner) if is_run_by_another else \
        found + [piece for piece in pieces(words[inner + 1:]) if is_an_address(piece, goes_out=True)]


def names_a_program_that_goes_out(word: str) -> bool:
    return bool(outside_commands.program_names(word.rpartition("=")[2]) & GOES_OUT)


def only_mentions_programs(words: list[str], start: int) -> bool:
    return only_reads_files(words) or ("git" in programs_in(words) and git_action(words[start + 1:]) in GIT_ONLY_RECORDS)


def addresses_beside_the_program(words: list[str], start: int) -> list[str]:
    before, given = words[:start], words[start + 1:]
    programs = outside_commands.program_names(words[start]) if start < len(words) else frozenset()
    is_open_ended = bool(programs & GOES_OUT)
    goes_out = is_open_ended or ("git" in programs and git_action(given) in GIT_WITH_AN_ADDRESS)
    operands = [word for word in without_module_names(given) if not word.startswith("-")]
    options = [word for word in given if word.startswith("-")]
    found = [piece for piece in pieces([*before, *options, *words[start:start + 1], *operands]) if is_an_address(piece, goes_out)]
    if is_open_ended:
        already = set(found)
        found += [piece for piece in pieces(operands) if piece not in already and names_a_place(piece)]
    return found


def git_action(given: list[str]) -> str:
    return next(iter(given[outside_commands.skipped_options(given, 0, outside_commands.GIT_VALUED_OPTIONS):]), "")


def without_module_names(words: list[str]) -> list[str]:
    return [word for before, word in zip(["", *words], words) if before != MODULE_OPTION]


def names_a_place(word: str) -> bool:
    is_plain_detail = bool(PATH_START.match(word) or SMALL_NUMBER.fullmatch(word)) or word.lower() in RECORD_TYPES
    return not (is_plain_detail or word.startswith(("%", "+")) or is_local(word))


def host_in(address: str) -> str:
    rest = SCHEME.sub("", address, count=1)
    return re.split(r"[/?#]", rest, maxsplit=1)[0].rpartition("@")[2]


def is_local(address: str) -> bool:
    host = host_in(address)
    host = host.strip("[]") if host.startswith("[") or host.count(":") > 1 else host.partition(":")[0]
    if host.lower().rstrip(".") in LOCAL_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_an_address(piece: str, goes_out: bool) -> bool:
    if SOCKET_FILE.search(piece):
        return True
    if found := SCHEME.search(piece):
        address = piece[found.start():]
        return not (LOCAL_SCHEME.match(address) or is_local(address))
    if PATH_START.match(piece) or is_local(piece):
        return False
    if (signed_in := SIGNED_IN_ADDRESS.match(piece)) and not PACKAGE_VERSION.fullmatch(signed_in["host"]):
        return "." in signed_in["host"] or ":" in piece
    return is_a_number_address(piece) or is_a_named_host(piece, goes_out)


def is_a_number_address(piece: str) -> bool:
    host = piece.partition("/")[0]
    if host.count(":") > 1:
        return is_ip(host.strip("[]"))
    host = host.partition(":")[0]
    return host.count(".") == 3 and is_ip(web_host.older_ipv4_form(host))


def is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def is_a_named_host(piece: str, goes_out: bool) -> bool:
    host, slash, _ = piece.lstrip("@.").partition("/")
    if not goes_out and LINE_OR_TEST.search(host) and not slash:
        return False
    name = host.partition(":")[0]
    if not DOTTED.fullmatch(name):
        return False
    ending = name.rstrip(".").rsplit(".", 1)[-1]
    return bool(TOP_LEVEL.fullmatch(ending)) and (goes_out or bool(slash) or ending.lower() not in LOCAL_ENDINGS)
