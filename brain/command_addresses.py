import ipaddress
import itertools
import logging
import math
import re
import unicodedata

import command_options
import outside_commands
import policy
import shell_text
import web_host

log = logging.getLogger("brain")

MOST_STEPS = 4_000_000
STEPS_FOR_A_PART = 300
STEPS_FOR_A_WORD = 100


class TooMuchWork(Exception):
    pass


class Work:
    def __init__(self):
        self.left = MOST_STEPS

    def spend(self, steps: int) -> None:
        self.left -= steps
        if self.left < 0:
            raise TooMuchWork

    def spend_on(self, parts: list[list[str]]) -> None:
        self.spend(STEPS_FOR_A_PART * len(parts) + STEPS_FOR_A_WORD * sum(map(len, parts)))

EXPANSION = re.compile(r"\$\((?P<run>[^()`]*)\)|`(?P<run_too>[^`]*)`|\$\{[^{}]*\}|\$\w+|%\w+%")
STAND_IN = shell_text.STAND_IN
MOST_COMMAND_CHARS = shell_text.MOST_COMMAND_CHARS
MOST_NESTED_EXPANSIONS = 20
UNREADABLE = "\ufffd"
JOINED_LINES = re.compile(r"\\\r?\n")
JOINED_WINDOWS_LINES = re.compile(r"[`^]\r?\n")
QUOTED = r"\\.|'[^']*'|\"(?:\\.|[^\"\\])*+\""
IN_QUOTES = re.compile(QUOTED, re.DOTALL)
WORD = re.compile(r"(?:" + QUOTED + r"|[^\s\"'\\;&|()<>])+", re.DOTALL)
BRACES_OR_QUOTED = re.compile(QUOTED + r"|\$\{[^{}]*\}|\{(?P<listed>[^{}]*)\}", re.DOTALL)
RANGE = re.compile(r"(?P<first>[a-z]|-?\d+)\.\.(?P<last>[a-z]|-?\d+)(?:\.\.-?\d+)?")
MAY_BE_A_RANGE = ".."
HOLDS_NO_LIST = re.compile(QUOTED + r"|\$\{[^{}]*\}", re.DOTALL)
MOST_SPELLINGS = 100
COMMENT = re.compile(QUOTED + r"|(?<![^\s;&|()])(?P<comment>#[^\n]*)", re.DOTALL)
HOLDS, LETS_GO = shell_text.HOLDS, shell_text.LETS_GO
HELD = re.compile("[" + "".join(map(chr, LETS_GO)) + "]")
HELD_SPACE = re.compile("[" + "".join(chr(HOLDS[ord(sign)]) for sign in " \t\n") + "]")
ESCAPED = re.compile(r"\\([\\\"$`])")
MOST_COMMANDS_INSIDE_COMMANDS = 6
FILLED_IN = re.compile(r"\{\}")
BRACES = "{}"
BRACES_AS_A_WORD = f"'{BRACES}'"
NAMES_NOTHING = "localhost"
UNCLEAR_PROGRAM = re.compile(r"[$*?\[\]^`" + STAND_IN + chr(HOLDS[ord("{")]) + "]")
TESTS = frozenset({"[", "[["})
SPLITTERS = re.compile(r"[\"'\\]")
COMMAND_END = re.compile(r"&&|\|\||[;&|\n\r(){}]")
WORD_END = re.compile(r"[\s=,<>\[\]]+")
SCHEME = re.compile(r"(?<![a-z0-9+.-])[a-z0-9+.-]+:/+", re.IGNORECASE)
LOCAL_SCHEME = re.compile(r"file:/", re.IGNORECASE)
SOCKET_FILE = re.compile(r"/dev/(?:tcp|udp)/|/inet[46]?/(?:tcp|udp)/", re.IGNORECASE)
INTO_A_FILE = re.compile(QUOTED + r"|(?P<file>(?<![\w.$`-])\d*>{1,2}\s*[/~.][^\s;&|<>()'\"\\$`]*(?=[\s;&|)]|$))", re.DOTALL)
STARTS_A_COMMAND = re.compile(r"[!|]|\bshell\b")
SETTING_NAME = re.compile(r"\A[\w:.@/+-]*=")
SHARED_FOLDER = re.compile(r"(?<![\w:\\/])(?:\\\\|//)[\w.-]+[\\/][\w$]")
SIGNED_IN_ADDRESS = re.compile(r"[^\s@/]*@(?P<host>[^\s@/:]+)")
PACKAGE_VERSION = re.compile(r"v?\d+(?:\.\d+){0,2}(?:[-+][\w.]+)?")
DOTTED = re.compile(r"[\w-]+(?:\.[\w-]+)+\.?")
TOP_LEVEL = re.compile(r"[^\W\d_]{2,}|xn--[a-z0-9-]+", re.IGNORECASE)
PATH_START = re.compile(r"(?:/|~(?![^/]*:)|\.{1,2}(?:/|$))")
PATH_SIGNS = "/~."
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
GOES_OUT = outside_commands.FETCHING_PROGRAMS | frozenset({
    "host", "ping", "ping4", "ping6", "fping", "hping3", "arping", "traceroute", "traceroute6", "tracepath", "mtr", "nmap",
    "resolvectl", "systemd-resolve", "getent", "avahi-resolve", "delv", "kdig", "rdap", "rsync", "finger", "rpcinfo", "smbclient",
    "nbtscan", "ssh-keyscan", "ab", "wrk", "test-netconnection", "resolve-dnsname", "tracert", "pathping", "adig", "ahost", "unbound-host",
    "dnstracer", "dnsrecon", "fierce", "ntpdate", "sntp", "ntpdig", "rdate", "showmount", "rsh", "rlogin", "mosh", "autossh", "ssh-copy-id",
    "tftp", "snmpget", "snmpwalk", "iperf", "iperf3", "nping", "masscan", "httping", "tcptraceroute", "nmblookup", "rpcclient", "lftp",
    "ss", "tcpdump", "arp", "route"})
TAKES_PATHS = frozenset({"rsync", "scp", "sftp", "smbclient", "gh", "npx", "bunx", "uvx"})
TAKES_LINKS = frozenset({"curl", "wget", "wget2", "iwr", "irm", "invoke-webrequest", "invoke-restmethod", "http", "https", "httpie", "xh", "aria2c",
                         "lynx", "w3m", "links", "elinks", "yt-dlp", "youtube-dl", "ab", "wrk", "httping", "lftp"})
LOOKS_UP_NAMES = GOES_OUT - TAKES_PATHS - TAKES_LINKS
MAY_BE_GIVEN_NO_NAME = frozenset({"ss", "tcpdump", "arp", "route"})
SIGNS_IN = frozenset({"ssh", "sftp", "scp", "rsync", "mosh", "autossh", "ssh-copy-id", "rsh", "rlogin"})
ASKS_FOR_RECORDS = frozenset({"dig", "host", "nslookup", "drill", "kdig", "delv", "resolvectl", "adig", "ahost", "unbound-host", "dnsrecon"})
SWITCHES_WITH_A_PLUS = frozenset({"dig", "kdig", "delv"})
PLUS_SWITCH = re.compile(r"\+[a-zA-Z][\w-]*")
NAME_JOINED_TO_ITS_OPTION = re.compile(r"-[qx].+")
PLAIN_OPTION = re.compile(r"-{1,2}[a-zA-Z0-9][\w-]*")
SHORT_WITH_A_NUMBER = re.compile(r"-[a-zA-Z]\d{1,5}(?:[-.]\d{1,5})?")
SOCKET_WORDS = frozenset("""
all connected synchronized bucket big established syn-sent syn-recv fin-wait-1 fin-wait-2 time-wait closed close-wait last-ack listening closing
state exclude dst src dport sport dev fwmark cgroup autobound and or not eq ne neq ge le gt lt geq leq inet inet6 link unix netlink vsock tipc xdp
tcp mptcp udp raw packet dccp sctp
""".split())
PLAIN_WORDS = {"ss": SOCKET_WORDS,
               "tcpdump": frozenset("host src dst net port portrange tcp udp icmp icmp6 arp ip ip6 ether proto and or not less greater".split()),
               "route": frozenset("add del default gw dev netmask metric".split())}
SIGNS_BETWEEN_WORDS = re.compile(r"[!&|*]+|\*?:[\w*-]+")
PLAIN_VALUES = {"tcpdump": frozenset({"-i", "-c", "-s", "-w", "-r", "-C", "-G", "-W"})}
PATH_OPTIONS = {
    "curl": frozenset({"-o", "-T", "-E", "-b", "-c", "-D", "-d", "-F", "-w", "--output", "--output-dir", "--upload-file", "--cert",
                       "--cacert", "--capath", "--key", "--cookie", "--cookie-jar", "--dump-header", "--data", "--data-binary", "--data-raw",
                       "--data-urlencode", "--form", "--unix-socket", "--netrc-file", "--trace", "--trace-ascii", "--stderr", "--write-out"}),
    "wget": frozenset({"-O", "-o", "-a", "-P", "--output-document", "--output-file", "--append-output", "--directory-prefix",
                       "--post-file", "--body-file", "--load-cookies", "--save-cookies", "--ca-certificate", "--certificate", "--private-key"}),
    "aria2c": frozenset({"-d", "-o", "-l", "--dir", "--out", "--log"}),
    "yt-dlp": frozenset({"-o", "-P", "--output", "--paths", "--cookies", "--config-locations"}),
    "ssh": frozenset({"-i", "-F", "-S", "-E"}), "ssh-copy-id": frozenset({"-i"}), "nc": frozenset({"-U"}),
    "nmap": frozenset({"-oN", "-oX", "-oG", "-oA"})}
PATH_OPTIONS["youtube-dl"], PATH_OPTIONS["wget2"] = PATH_OPTIONS["yt-dlp"], PATH_OPTIONS["wget"]
LETTERS_THAT_TAKE_NOTHING = {"curl": "sSfLkgiIvOjJN46#", "wget": "qcSrkKpN", "nc": "lkvzuN46n", "tcpdump": "nvqtAxXelSp"}
REMOTE_ARCHIVES = frozenset({"tar", "gtar", "bsdtar", "cpio", "mt"})
ANY_DOTTED_NAME = frozenset({"ipset", "tshark", "iptables", "ip6tables"})
GO_WITH_A_PACKAGE = frozenset({"get", "install", "list", "mod", "env"})
VERSION_MARK = "@"
FETCHES_WHAT_IS_MISSING = "-mod=mod"
WRITE_OUT_MARK = "%"
COMMAND_MARKS = "!|&"
PATH_INSIDE = re.compile(r"[/~][^\s]*\w\.\w")
GIT_HELPER = re.compile(r"[a-z][a-z0-9+.-]*::", re.IGNORECASE)
RECORD_TYPES = frozenset({"a", "aaaa", "any", "caa", "cname", "mx", "ns", "ptr", "soa", "srv", "txt"})
PACKAGE_PROGRAMS = frozenset({"npm", "pnpm", "yarn", "pip", "pip3", "pipx", "snap", "flatpak", "brew", "cargo", "gem", "go", "winget", "choco"})
PYTHON = re.compile(r"python[\d.]*|py|pypy3?")
PIP_AS_A_MODULE = ("-m", "pip")
ASKS_A_PACKAGE_SITE = frozenset({"view", "info", "show", "search", "find", "index", "list", "outdated", "remote-info", "add", "get", "install"})
FED_BY_WHAT_CAME_BEFORE = frozenset({"xargs", "parallel"})
SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish", "powershell", "pwsh", "cmd"})
READS_ITS_ORDERS = SHELLS | {"python", "python3", "perl", "ruby", "node", "php", "lua"}
RUNS_ANOTHER_PROGRAM = frozenset(outside_commands.WRAPPER_VALUED_OPTIONS) | {
    "su", "runuser", "script", "strace", "ltrace", "systemd-run", "unshare", "nsenter", "numactl", "xvfb-run", "dbus-run-session",
    "torsocks", "proxychains", "proxychains4", "firejail", "bwrap", "fakeroot", "entr", "hyperfine", "caffeinate", "start", "call",
    "trap", "tmux", "screen", "xterm", "konsole", "gnome-terminal"}
SPLITS_ITS_OPTION = re.compile(r"-[a-zA-Z0]*S.*|--s.*", re.DOTALL)
TAKES_NO_LONG_OPTIONS = frozenset({"echo", "printf", "true", "false", "test", "[", "type", "sleep", "cd", "pushd", "popd", "pwd"})
REVIEWED_OPTIONS = command_options.REVIEWED_OPTIONS
RUNS_A_LATER_WORD = RUNS_ANOTHER_PROGRAM | {"docker", "podman", "kubectl", "lxc-attach", "pct", "adb", "make", "poetry", "pipenv", "uv"}
MAY_RUN_ANOTHER = command_options.HAS_RISKY_OPTIONS
MOST_LATER_PROGRAMS = 10
JOINS_ITS_WORDS = frozenset({"eval", "watch", "parallel"})
RUNS_ITS_INPUT = SHELLS | FED_BY_WHAT_CAME_BEFORE | {"ssh", "su", "sudo", "at", "batch", "crontab"}
RUNS_WHAT_IT_FINDS = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
ASKS_WHERE_IT_IS = (["command", "-v"], ["command", "-V"])
READS_A_FILTER = ("-F", "--filter")
TELLS_ABOUT_ITSELF = outside_commands.LOCAL_ONLY_ARGUMENTS | {"-V", "-v", "-h"}
GIT_ONLY_RECORDS = frozenset({"add", "commit", "tag", "log", "show", "diff", "grep", "stash", "notes", "branch", "checkout", "switch", "merge"})
GIT_WITH_AN_ADDRESS = outside_commands.GIT_FETCHING_COMMANDS | {"push", "archive", "remote", "submodule", "send-email"}


def addresses_in(command) -> list[str]:
    if len(str(command or "")) > MOST_COMMAND_CHARS:
        return [UNREADABLE]
    work = Work()
    try:
        return list(dict.fromkeys(found for text in readings(command, work) for found in addresses_in_text(text, work)))
    except TooMuchWork:
        return [UNREADABLE]
    except Exception:
        log.exception("could not read a command, so it is asked about")
        return [UNREADABLE]


def readings(command, work: Work) -> list[str]:
    as_given = str(command or "")
    in_plain_signs = unicodedata.normalize("NFKC", as_given)
    text = JOINED_LINES.sub("", in_plain_signs)
    spellings = (text, JOINED_WINDOWS_LINES.sub("", text), without_comments(text))
    loosely = [FILLED_IN.sub(BRACES_AS_A_WORD, with_brace_lists_apart(reading, work)) for reading in dict.fromkeys(spellings)]
    as_bash = [as_the_shell_reads_it(spelling, work) for spelling in dict.fromkeys((as_given, in_plain_signs))]
    return list(dict.fromkeys([*as_bash, *loosely]))


def as_the_shell_reads_it(text: str, work: Work) -> str:
    work.spend(len(text))
    reading = shell_text.read(text)
    outlined = [words for outline in reading.outlines for words in outside_commands.words_of_parts(outline)]
    work.spend_on(outlined)
    is_unclear = not reading.is_clear or outside_commands.hides_a_word(reading) or any(map(may_be_given_an_option, with_later_programs(outlined)))
    runs_a_body = any(outside_commands.program_names(word) & RUNS_ITS_INPUT for words in outlined for word in words)
    fed = [as_the_shell_reads_it(body, work) for body in reading.bodies if runs_a_body]
    return "\n".join([with_brace_lists_apart("\n".join(reading.texts), work), *([UNREADABLE] if is_unclear else ()), *fed])


def may_be_given_an_option(words: list[str]) -> bool:
    start = outside_commands.command_start(words)
    is_fed = any(outside_commands.program_names(word) & FED_BY_WHAT_CAME_BEFORE for word in words[:start])
    if is_fed and any(HELD_SPACE.search(word) and holds_a_risky_program(word) for word in words[start:]):
        return True
    return command_options.may_be_given_an_option(programs_in(words), words[start + 1:], is_fed)


def holds_a_risky_program(quoted: str) -> bool:
    return any(command_options.takes_risky_options(programs_in(words)) for words in commands_in_a_word(quoted))


def without_comments(text: str) -> str:
    return COMMENT.sub(lambda found: "" if found["comment"] else found.group(0), text)


def with_brace_lists_apart(text: str, work: Work) -> str:
    return WORD.sub(lambda word: every_spelling(word.group(0), work) if "{" in word.group(0) else word.group(0), text)


def every_spelling(word: str, work: Work) -> str:
    parts, end = [], 0
    for found in BRACES_OR_QUOTED.finditer(word):
        listed = found["listed"]
        if listed and "," in listed:
            parts += [[word[end:found.start()]], listed.split(",")]
            end = found.end()
        elif listed and MAY_BE_A_RANGE in listed:
            if (counted := words_in_range(listed)) is None:
                return word if found.group(0) == word else UNREADABLE
            parts += [[word[end:found.start()]], counted]
            end = found.end()
    parts.append([word[end:]])
    if still_lists_words("".join(literal for literal, *_ in parts[::2])) or math.prod(map(len, parts)) > MOST_SPELLINGS:
        return f"{word} {UNREADABLE}"
    work.spend(len(word) * math.prod(map(len, parts)))
    return " ".join(map("".join, itertools.product(*parts)))


def words_in_range(listed: str) -> list[str] | None:
    found = RANGE.fullmatch(listed)
    if not found or found["first"].isalpha() != found["last"].isalpha():
        return None
    if not found["first"].isalpha():
        return [found["first"], found["last"]]
    first, last = sorted((ord(found["first"]), ord(found["last"])))
    return [chr(letter) for letter in range(first, last + 1)]


def still_lists_words(text: str) -> bool:
    plain = HOLDS_NO_LIST.sub("", text)
    first, last = plain.find("{"), plain.rfind("}")
    return 0 <= first < plain.find(",", first) < last


def addresses_in_text(whole: str, work: Work, depth: int = 0) -> list[str]:
    work.spend(len(whole))
    text = with_expansions_apart(whole)
    shared = [found.group(0) for found in SHARED_FOLDER.finditer(text)]
    given = held_parts_of(without_files_written(text))
    parts, held = parts_of(given), with_later_programs(given)
    work.spend_on(parts)
    work.spend_on(held)
    is_unclear = UNREADABLE in whole
    unreadable = [UNREADABLE] if is_unclear or holds_what_cannot_be_read(text, parts, held) else []
    inside = [found for words in held for found in addresses_run_inside(words, work, depth)]
    sockets = [word for words in parts_of(held_parts_of(text)) for word in pieces(words) if SOCKET_FILE.search(word)]
    first = shared + unreadable + inside + sockets
    if all(only_reads_files(words) for words in parts):
        return first
    looks_up = any(LOOKS_UP_NAMES & outside_commands.program_names(word) for words in parts for word in words)
    cut_off = [words[0] for words in parts if looks_up and is_an_address(words[0].lstrip(PATH_SIGNS), goes_out=not PATH_START.match(words[0]))]
    return first + cut_off + [found for words in (*parts, *map(with_quoted_words_left_out, given)) for found in addresses_in_part(words)] + \
        [found for words in held for found in names_looked_up(words)]


def with_later_programs(held: list[list[str]]) -> list[list[str]]:
    return held + [words[later:] for words in held for later in later_programs(words)]


def later_programs(words: list[str]) -> list[int]:
    if not programs_in(words) & RUNS_A_LATER_WORD:
        return []
    start = outside_commands.command_start(words)
    found = [index for index in range(start + 1, len(words)) if outside_commands.program_names(words[index]) & MAY_RUN_ANOTHER]
    if len(found) > MOST_LATER_PROGRAMS:
        raise TooMuchWork
    return found


def addresses_run_inside(words: list[str], work: Work, depth: int) -> list[str]:
    commands = [command for command in commands_inside(words) if command.strip()]
    if commands and depth >= MOST_COMMANDS_INSIDE_COMMANDS:
        return [UNREADABLE]
    texts = [text for command in map(as_a_command, commands) for text in dict.fromkeys((as_the_shell_reads_it(command, work), command))]
    return [found for text in texts for found in addresses_in_text(text, work, depth + 1)]


def as_a_command(text: str) -> str:
    return STARTS_A_COMMAND.sub("\n", SETTING_NAME.sub("", text.translate(LETS_GO).strip()))


def commands_inside(words: list[str]) -> list[str]:
    start = outside_commands.command_start(words)
    before, given = words[:start], words[start + 1:]
    found = command_options.commands_in_settings([word for word in before if outside_commands.ENV_ASSIGNMENT.match(word)])
    joining = next((index for index, word in enumerate(before) if outside_commands.program_names(word) & JOINS_ITS_WORDS), start)
    found += [" ".join(words[joining + 1:]).translate(LETS_GO)] if joining < start else []
    found += [word for word in words[:joining + 1] if may_hold_a_command(word) and not outside_commands.ENV_ASSIGNMENT.match(word)]
    programs = programs_in(words)
    if programs & RUNS_ANOTHER_PROGRAM:
        found += [word for word in given if may_hold_a_command(word)]
    return found + command_options.commands_in_options(programs, given)


def may_hold_a_command(word: str) -> bool:
    is_a_word_of_signs = bool(HELD.search(word)) and not word.startswith("-") and word.translate(LETS_GO) != BRACES
    return bool(HELD_SPACE.search(word)) or is_a_word_of_signs


def without_files_written(text: str) -> str:
    def apart(found: re.Match) -> str:
        return " " if found["file"] and not SOCKET_FILE.search(found["file"]) else found.group(0)
    return INTO_A_FILE.sub(apart, text)


def held_parts_of(text: str) -> list[list[str]]:
    return [words for part in COMMAND_END.split(with_quotes_held_together(text)) if (words := SPLITTERS.sub("", part).split())]


def parts_of(held: list[list[str]]) -> list[list[str]]:
    found = []
    for given in held:
        beside, apart = [], []
        for word in given:
            first, *others = commands_in_a_word(word) if HELD.search(word) else [[word]]
            beside += first
            apart += others
        found += [beside, *apart]
    return [words for words in found if words]


def with_quoted_words_left_out(words: list[str]) -> list[str]:
    return [NAMES_NOTHING if HELD.search(word) else word for word in words]


def commands_in_a_word(word: str) -> list[list[str]]:
    return [part.split() for part in COMMAND_END.split(SPLITTERS.sub("", word.translate(LETS_GO)))]


def asks_a_package_site(command) -> bool:
    try:
        return names_a_package_site(command, Work())
    except TooMuchWork:
        return True


def names_a_package_site(command, work: Work) -> bool:
    return any((programs_in(words) & PACKAGE_PROGRAMS or runs_pip_as_a_module(words)) and ASKS_A_PACKAGE_SITE & set(words)
               for text in readings(command, work) for words in parts_of(held_parts_of(with_expansions_apart(text))))


def runs_pip_as_a_module(words: list[str]) -> bool:
    return is_python(programs_in(words)) and PIP_AS_A_MODULE in zip(words, words[1:])


def is_python(programs: frozenset[str]) -> bool:
    return any(PYTHON.fullmatch(program) for program in programs)


def with_expansions_apart(text: str) -> str:
    for _ in range(MOST_NESTED_EXPANSIONS):
        run = [inside for found in EXPANSION.finditer(text) if (inside := found["run"] or found["run_too"])]
        shorter = "\n".join([EXPANSION.sub(STAND_IN, text), *run])
        if shorter == text:
            break
        text = shorter
    return text


def with_quotes_held_together(text: str) -> str:
    return IN_QUOTES.sub(lambda found: held_together(found.group(0)), text)


def held_together(quoted: str) -> str:
    if quoted.startswith("\\"):
        return quoted[1:].translate(HOLDS)
    inside = quoted[1:-1]
    return (ESCAPED.sub(r"\1", inside) if quoted.startswith('"') else inside).translate(HOLDS)


def holds_what_cannot_be_read(text: str, parts: list[list[str]], held: list[list[str]]) -> bool:
    if EXPANSION.search(text):
        return True
    runs_a_string = any(outside_commands.program_names(word) & RUNS_ANOTHER_PROGRAM for words in parts for word in words)
    return any(cannot_be_read(words) for words in (*held, *(parts if runs_a_string else ())))


def cannot_be_read(words: list[str]) -> bool:
    if words[-2:-1] and words[-2] in RUNS_WHAT_IT_FINDS and outside_commands.program_names(words[-1]) & GOES_OUT:
        return True
    start = outside_commands.command_start(words)
    if splits_an_option_itself(words[:start]) or command_options.sets_options_unseen(words[:start]):
        return True
    if start >= len(words):
        return waits_for_orders(words)
    if is_an_unclear_program(words[start]):
        return True
    programs, given = outside_commands.program_names(words[start]), words[start + 1:]
    if programs & READS_ITS_ORDERS:
        return waits_for_orders(words[start:])
    if programs & outside_commands.ONLY_READ_FILES - TAKES_NO_LONG_OPTIONS and not command_options.runs_only_what_is_reviewed(programs, given):
        return True
    if programs & command_options.KEEPS_COMMANDS and command_options.sets_options_unseen(given):
        return True
    if "git" in programs and command_options.holds_an_unclear_git_setting(given):
        return True
    if "git" in programs and git_action(given) not in GIT_ONLY_RECORDS and names_a_git_helper(given):
        return True
    if not programs & GOES_OUT:
        return False
    is_fed = any(outside_commands.program_names(word) & FED_BY_WHAT_CAME_BEFORE for word in words[:start])
    if programs & MAY_BE_GIVEN_NO_NAME:
        return is_fed or any(word.startswith(READS_A_FILTER) for word in given)
    says_no_name = is_said_without_a_name if programs & LOOKS_UP_NAMES else is_said_with_a_dash
    names_nothing = all(says_no_name(word, programs) for word in given) and not (given and set(given) <= TELLS_ABOUT_ITSELF)
    return is_fed or (names_nothing and not only_asks_where_it_is(words[:start], given))


def splits_an_option_itself(before: list[str]) -> bool:
    is_env = any("env" in outside_commands.program_names(word) for word in before)
    return is_env and any(SPLITS_ITS_OPTION.fullmatch(word) for word in before)


def names_a_git_helper(given: list[str]) -> bool:
    return any(GIT_HELPER.match(address) for word in given for address in (word, word.partition("=")[2]))


def only_asks_where_it_is(before: list[str], given: list[str]) -> bool:
    return not given and before[-2:] in ASKS_WHERE_IT_IS


def is_said_with_a_dash(word: str, programs: frozenset[str]) -> bool:
    return word.startswith("-")


def is_said_without_a_name(word: str, programs: frozenset[str]) -> bool:
    return word.startswith("-") or is_a_plain_detail(word, programs)


def waits_for_orders(words: list[str]) -> bool:
    last = max((index for index, word in enumerate(words) if outside_commands.program_names(word) & READS_ITS_ORDERS), default=None)
    if last is None:
        return False
    options = list(itertools.takewhile(lambda word: word.startswith("-"), words[last + 1:]))
    after = words[last + 1 + len(options):]
    return not set(options) & TELLS_ABOUT_ITSELF and (not after or (after[0].startswith("<") and not after[0].startswith("<<")))


def is_an_unclear_program(program: str) -> bool:
    if "=" in program or HELD_SPACE.search(program) or program in TESTS:
        return False
    return bool(UNCLEAR_PROGRAM.search(program.rsplit("/", 1)[-1]))


def programs_in(words: list[str]) -> frozenset[str]:
    start = outside_commands.command_start(words)
    return outside_commands.program_names(words[start]) if start < len(words) else frozenset()


def only_reads_files(words: list[str]) -> bool:
    return bool(programs_in(words) & outside_commands.ONLY_READ_FILES)


def pieces(words: list[str]) -> list[str]:
    return [piece for word in words for piece in WORD_END.split(word) if piece]


def addresses_in_part(words: list[str]) -> list[str]:
    start = outside_commands.command_start(words)
    found = addresses_beside_the_program(words, start)
    inner = program_that_goes_out(words, start)
    if inner is None or only_mentions_programs(words, start):
        return found
    if is_run_by_another(words, start, inner):
        return found + addresses_beside_the_program(words, inner)
    signs = PATH_SIGNS if outside_commands.program_names(as_a_program(words[inner])) & LOOKS_UP_NAMES else ""
    return found + [piece for piece in pieces(words[inner + 1:]) if is_an_address(piece.lstrip(signs) if signs else piece, goes_out=True)]


def program_that_goes_out(words: list[str], start: int) -> int | None:
    return next((index for index, word in enumerate(words) if index != start and names_a_program_that_goes_out(word)), None)


def is_run_by_another(words: list[str], start: int, inner: int) -> bool:
    return "=" not in words[inner] and (inner < start or bool(programs_in(words) & RUNS_ANOTHER_PROGRAM))


def as_a_program(word: str) -> str:
    return word.rpartition("=")[2].lstrip(COMMAND_MARKS)


def names_a_program_that_goes_out(word: str) -> bool:
    return bool(outside_commands.program_names(as_a_program(word)) & GOES_OUT)


def only_mentions_programs(words: list[str], start: int) -> bool:
    return only_reads_files(words) or ("git" in programs_in(words) and git_action(words[start + 1:]) in GIT_ONLY_RECORDS)


def names_looked_up(words: list[str]) -> list[str]:
    start = outside_commands.command_start(words)
    inner = program_that_goes_out(words, start)
    places = [start] if inner is None or not is_run_by_another(words, start, inner) else [start, inner]
    return [name for place in places if place < len(words) and (programs := outside_commands.program_names(words[place])) & LOOKS_UP_NAMES
            for name in places_given_to(programs, held_words_as_given(programs, words[place + 1:]))]


def held_words_as_given(programs: frozenset[str], given: list[str]) -> list[str]:
    return [piece for word in given for piece in HELD.split(word) if piece] if programs & MAY_BE_GIVEN_NO_NAME else given


def addresses_beside_the_program(words: list[str], start: int) -> list[str]:
    before, given = words[:start], words[start + 1:]
    programs = outside_commands.program_names(words[start]) if start < len(words) else frozenset()
    git_settings = command_options.named_git_settings(given) if "git" in programs else []
    given = command_options.without_git_setting_names(given) if "git" in programs else given
    goes_out = bool(programs & (GOES_OUT | ANY_DOTTED_NAME)) or ("git" in programs and git_action(given) in GIT_WITH_AN_ADDRESS)
    operands = [word for word in without_module_names(programs, given) if not word.startswith("-")]
    options = [word for word in given if word.startswith("-")]
    found = computers_in_settings([*before, *given]) + computers_named_by(git_settings)
    found += [piece for piece in pieces([*before, *options, *words[start:start + 1], *operands]) if is_an_address(piece, goes_out)]
    found += [piece for value in command_options.computers_in_options(programs, given) for piece in pieces([value])
              if names_a_place(piece, programs)]
    if programs & REMOTE_ARCHIVES:
        found += [piece for piece in pieces(given) if ":" in piece and is_an_address(piece, goes_out=True)]
    if "go" in programs:
        found += packages_fetched(given)
    if programs & GOES_OUT:
        already = set(found)
        found += [piece for piece in places_given_to(programs, given) if piece not in already]
    return found


def computers_in_settings(words: list[str]) -> list[str]:
    settings = [(name, value or after) for word, after in zip(words, [*words[1:], ""]) for name, has_value, value in [word.partition("=")]
                if has_value or name.startswith("--")]
    return computers_named_by(settings)


def computers_named_by(settings: list[tuple[str, str]]) -> list[str]:
    return [piece for name, value in settings if command_options.NAMES_A_COMPUTER.search(name) for piece in pieces([value])
            if is_an_address(piece, goes_out=True)]


def packages_fetched(given: list[str]) -> list[str]:
    may_fetch_all = git_action(given) in GO_WITH_A_PACKAGE or FETCHES_WHAT_IS_MISSING in given
    return [piece for word in given if not word.startswith("-") for piece in pieces([word])
            if (may_fetch_all or VERSION_MARK in piece) and is_an_address(piece.partition(VERSION_MARK)[0], goes_out=True)]


def places_given_to(programs: frozenset[str], given: list[str]) -> list[str]:
    looks_up = bool(programs & LOOKS_UP_NAMES)
    found = []
    for before, word in zip(["", *given], given):
        if word.startswith("-") and len(word) > 1:
            found += names_in_an_option(programs, word, looks_up)
        elif not takes_a_plain_value(programs, before):
            may_be_a_path = bool(programs & TAKES_PATHS) or takes_a_path(programs, before)
            found += [piece for piece in pieces([word]) if not (may_be_a_path and PATH_START.match(piece)) and names_a_place(piece, programs)]
    return found


def names_in_an_option(programs: frozenset[str], word: str, looks_up: bool) -> list[str]:
    is_spelled_out = word.startswith("--") or "=" in word
    name, has_value, value = word.partition("=") if is_spelled_out else (word[:2], len(word) > 2, word[2:])
    if programs & TAKES_PATHS or not has_value or {name, word} & listed_paths(programs):
        return []
    if not looks_up:
        return [value] if PATH_START.match(value) or PATH_INSIDE.search(value) else []
    if is_spelled_out:
        return [piece for piece in pieces([value]) if names_a_place(piece, programs)]
    holds_a_name = programs & ASKS_FOR_RECORDS and NAME_JOINED_TO_ITS_OPTION.fullmatch(word)
    is_plain = SHORT_WITH_A_NUMBER.fullmatch(word) or PLAIN_OPTION.fullmatch(word)
    return [value] if holds_a_name or not is_plain else []


def listed_paths(programs: frozenset[str]) -> frozenset[str]:
    return frozenset().union(*(PATH_OPTIONS.get(program, frozenset()) for program in programs))


def takes_a_path(programs: frozenset[str], option: str) -> bool:
    return is_or_ends_with(option, listed_paths(programs), programs)


def takes_a_plain_value(programs: frozenset[str], option: str) -> bool:
    return is_or_ends_with(option, frozenset().union(*(PLAIN_VALUES.get(program, frozenset()) for program in programs)), programs)


def is_or_ends_with(option: str, listed: frozenset[str], programs: frozenset[str]) -> bool:
    if option in listed:
        return True
    letters = "".join(LETTERS_THAT_TAKE_NOTHING.get(program, "") for program in programs)
    is_joined = option.startswith("-") and not option.startswith("--") and len(option) > 2 and set(option[1:-1]) <= set(letters)
    return is_joined and f"-{option[-1]}" in listed


def git_action(given: list[str]) -> str:
    return next(iter(given[outside_commands.skipped_options(given, 0, outside_commands.GIT_VALUED_OPTIONS):]), "")


def without_module_names(programs: frozenset[str], words: list[str]) -> list[str]:
    says_a_message = "git" in programs and git_action(words) in GIT_ONLY_RECORDS
    if not (is_python(programs) or says_a_message):
        return words
    return [word for before, word in zip(["", *words], words) if before != MODULE_OPTION]


def is_a_plain_detail(word: str, programs: frozenset[str]) -> bool:
    if SMALL_NUMBER.fullmatch(word) or word == WRITE_OUT_MARK:
        return True
    if programs & ASKS_FOR_RECORDS and word.lower() in RECORD_TYPES:
        return True
    if programs & SWITCHES_WITH_A_PLUS and PLUS_SWITCH.fullmatch(word.partition("=")[0]):
        return True
    return bool(programs & MAY_BE_GIVEN_NO_NAME) and (
        bool(SIGNS_BETWEEN_WORDS.fullmatch(word)) or any(word.lower() in PLAIN_WORDS.get(program, ()) for program in programs))


def names_a_place(word: str, programs: frozenset[str]) -> bool:
    is_local_one = is_the_local_computer(word, programs) if programs & LOOKS_UP_NAMES else is_local(word)
    return not (is_a_plain_detail(word, programs) or is_local_one)


def is_the_local_computer(word: str, programs: frozenset[str]) -> bool:
    host = word.rpartition("@")[2] if programs & SIGNS_IN else word.removeprefix("@")
    return not re.search(r"[/?#@]", host) and is_local(host)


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
    host, slash, _ = piece.lstrip("@.~").partition("/")
    if not goes_out and LINE_OR_TEST.search(host) and not slash:
        return False
    name = host.partition(":")[0]
    if not DOTTED.fullmatch(name):
        return False
    ending = name.rstrip(".").rsplit(".", 1)[-1]
    return bool(TOP_LEVEL.fullmatch(ending)) and (goes_out or bool(slash) or ending.lower() not in LOCAL_ENDINGS)
