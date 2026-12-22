import functools
import re

import shell_text

COMMAND_BREAK = re.compile(r"&&|\|\||\$\(|[;&|\n\r`(){}\"']")
WEB_ADDRESS = re.compile(r"\b(?:https?|ftps?|wss?)://", re.IGNORECASE)
ENV_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
REDIRECTION = re.compile(r"\d*[<>]")
LONE_REDIRECTION = re.compile(r"\d*(?:<<<|<<-?|<>|>>|[<>])")
DURATION = re.compile(r"\d+(?:\.\d+)?[smhd]?")
FETCHING_PROGRAMS = frozenset({
    "gh", "curl", "wget", "wget2", "iwr", "irm", "invoke-webrequest", "invoke-restmethod", "http", "https", "xh",
    "aria2c", "lynx", "w3m", "links", "elinks", "ssh", "scp", "sftp", "nc", "ncat", "netcat", "socat", "telnet",
    "ftp", "whois", "yt-dlp", "youtube-dl", "httpie", "dig", "nslookup", "drill", "npx", "bunx", "uvx"})
LOCAL_ONLY_ARGUMENTS = frozenset({"--version", "--help"})
RUN_BY_AN_ALIAS = "!"
MOST_ALIAS_MARKS = 20
PART_END = re.compile(r"&&|\|\||[;&|\n\r(){}]")
MAY_HIDE_A_WORD = re.compile(r"\{|\$['\"]")
ONLY_READ_FILES = frozenset({
    "ls", "cat", "tac", "head", "tail", "grep", "egrep", "fgrep", "zgrep", "rgrep", "rg", "wc", "sort", "uniq", "cut", "tr", "nl",
    "diff", "cmp", "comm", "join", "paste", "column", "fold", "fmt", "file", "stat", "tree", "du", "df", "pwd", "echo", "printf",
    "cd", "pushd", "popd", "mkdir", "touch", "realpath", "readlink", "basename", "dirname", "md5sum", "sha1sum", "sha256sum",
    "sha512sum", "jq", "date", "whoami", "id", "uptime", "free", "ps", "uname", "which", "type", "true", "false", "test", "[",
    "sleep", "strings", "xxd", "od", "hexdump"})
PRINTS_OR_SEARCHES = frozenset({"echo", "printf", "grep", "tr"})
LEAVES_TEXT_ALONE = ONLY_READ_FILES | {"read", "tee", "for", "done", "fi", "exit", "return", "git"}
SPLITS_AT = {"cut": "-d", "sort": "-t"}
WORD_SEPARATOR_SETTING = "IFS=" + shell_text.SPELLED
SETS_A_VARIABLE = "-v"
GIT_ONLY_KEEPS = frozenset({"add", "commit", "status", "log", "diff", "show", "push"})
MESSAGE_OPTIONS = frozenset({"-m", "-am", "--message"})
SHELL_KEYWORDS = frozenset({"!", "if", "then", "else", "elif", "do", "while", "until", "in"})
WRAPPER_VALUED_OPTIONS = {
    "sudo": frozenset({"-u", "-g", "-p", "-C", "-D", "-r", "-t", "-U", "-T", "-R", "--user", "--group", "--prompt",
                       "--close-from", "--chdir", "--role", "--type", "--other-user", "--command-timeout", "--chroot",
                       "--host"}),
    "doas": frozenset({"-u", "-C"}),
    "env": frozenset({"-u", "-C", "-S", "--unset", "--chdir", "--split-string"}),
    "time": frozenset({"-f", "-o", "--format", "--output"}),
    "timeout": frozenset({"-s", "-k", "--signal", "--kill-after"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "ionice": frozenset({"-c", "-n", "-p", "-P", "-u", "--class", "--classdata"}),
    "nohup": frozenset(),
    "command": frozenset(),
    "exec": frozenset({"-a"}),
    "setsid": frozenset(),
    "xargs": frozenset({"-a", "-d", "-E", "-I", "-L", "-n", "-P", "-s", "--arg-file", "--delimiter", "--max-args",
                        "--max-procs", "--max-chars", "--replace", "--max-lines", "--process-slot-var"}),
    "stdbuf": frozenset({"-i", "-o", "-e", "--input", "--output", "--error"}),
    "flock": frozenset({"-w", "--wait", "--timeout", "-E", "--conflict-exit-code"}),
    "watch": frozenset({"-n", "--interval", "-q", "--equexit", "-s", "--shotsdir"}),
    "parallel": frozenset({"-j", "--jobs", "-a", "--arg-file", "-I", "-N", "-n", "-L", "-S", "--sshlogin", "--delay", "--timeout",
                           "--joblog", "--colsep", "-C", "-d", "--delimiter"}),
    "chrt": frozenset({"-T", "-P", "-D"}),
    "taskset": frozenset(),
    "chroot": frozenset(),
    "eval": frozenset(),
    "unbuffer": frozenset(),
    "coproc": frozenset(),
    "builtin": frozenset(),
    "busybox": frozenset(),
    "toybox": frozenset(),
    "sh": frozenset({"-o", "+o", "-O", "+O"}),
    "bash": frozenset({"-o", "+o", "-O", "+O", "--rcfile", "--init-file"}),
    "zsh": frozenset({"-o", "+o"}),
    "dash": frozenset({"-o", "+o"}),
    "ksh": frozenset({"-o", "+o"}),
    "fish": frozenset({"-C", "--init-command"}),
    "powershell": frozenset({"-executionpolicy", "-file", "-workingdirectory", "-outputformat", "-inputformat"}),
    "pwsh": frozenset({"-executionpolicy", "-file", "-workingdirectory", "-outputformat", "-inputformat"}),
    "cmd": frozenset(),
}
UV_VALUED_OPTIONS = frozenset({"--with", "--with-editable", "--with-requirements", "--python", "-p", "--project", "--directory",
                               "--package", "--extra", "--group", "--env-file", "--index", "--default-index", "--index-url",
                               "--extra-index-url", "--find-links", "-f", "--config-file", "--cache-dir"})
RUNNER_SUBCOMMANDS = {"uv": ("run", UV_VALUED_OPTIONS)}
WRAPPERS_WITH_A_DURATION = frozenset({"timeout"})
WRAPPERS_WITH_AN_OPERAND = frozenset({"flock", "chrt", "taskset", "chroot"})
WINDOWS_SWITCH_WRAPPERS = frozenset({"cmd"})
GIT_VALUED_OPTIONS = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix",
                                "--exec-path", "--attr-source"})
GIT_FETCHING_COMMANDS = frozenset({"fetch", "pull", "clone", "ls-remote", "request-pull"})
GIT_FETCHING_WITH = {"remote": frozenset({"update", "show", "prune"}), "submodule": frozenset({"update", "--remote"})}
OUTSIDE_SUBCOMMANDS = {"npm": frozenset({"view", "info", "show", "v", "exec", "x", "install", "i", "add", "ci"}),
                       "pnpm": frozenset({"dlx", "install", "i", "add"}), "yarn": frozenset({"install", "add", "dlx"}),
                       "pip": frozenset({"download", "index", "install"}), "pipx": frozenset({"run"}),
                       "uv": frozenset({"add"}), "docker": frozenset({"run"}), "kubectl": frozenset({"logs"}),
                       "openssl": frozenset({"s_client"}), "bun": frozenset({"add", "install", "i", "x"}),
                       "cargo": frozenset({"install"}), "podman": frozenset({"run"})}
NO_INSTALL_RUNNERS = frozenset({"npx"})
NO_INSTALL_OPTIONS = frozenset({"--no-install", "--no"})
INSTALL_OPTIONS = frozenset({"--yes", "-y"})
FALSE_VALUES = frozenset({"false", "0"})
RUNNER_VALUED_OPTIONS = frozenset({"-p", "--package", "-c", "--call", "-w", "--workspace", "--prefix", "--cache",
                                   "--userconfig", "--registry", "--loglevel", "--shell"})
RUNNER_FLAGS = frozenset({"-q", "--quiet", "-s", "--silent", "--verbose", "--offline", "--prefer-offline",
                          "--prefer-online", "--ignore-existing", "--workspaces", "-ws", "--include-workspace-root"})
END_OF_OPTIONS = "--"
BARE_INSTALLERS = frozenset({"yarn"})
VERSIONED_RUNNERS = {"go": "run"}
VERSION_MARK = "@"
OUTSIDE_SUBCOMMAND_PAIRS = {"aws": {"s3": frozenset({"cp", "sync"})}, "gcloud": {"storage": frozenset({"cat", "cp"})},
                            "uv": {"pip": frozenset({"download", "index", "install"}), "tool": frozenset({"run", "install"})},
                            "python": {"pip": frozenset({"download", "index", "install"})}}
PYTHON_NAME = re.compile(r"python[\d.]*")
REMOTE_PATH = ":"
NAMES_KEPT = 4096
PIP_NAME = re.compile(r"pip3?(?:\.\d+)*")


def reads_outside(command: str) -> bool:
    if WEB_ADDRESS.search(command) or any(part_reads_outside(part.split()) for part in COMMAND_BREAK.split(command)):
        return True
    is_too_long, may_hide = len(command) > shell_text.MOST_COMMAND_CHARS, bool(MAY_HIDE_A_WORD.search(command))
    if is_too_long:
        return may_hide
    reading = shell_text.read(command)
    if may_hide and (not reading.is_clear or hides_a_word(reading)):
        return True
    return any(part_reads_outside(words) for outline in reading.outlines for words in words_of_parts(outline))


def hides_a_word(reading: shell_text.Reading) -> bool:
    parts = [words for outline in reading.outlines for words in words_of_parts(outline)]
    if any(is_named_by_a_list(words) for words in parts):
        return True
    if any(shell_text.SPELLED in outline for outline in reading.inside_outlines):
        return True
    return any(shell_text.SPELLED in outline for outline in reading.outlines) and not all(map(leaves_spelled_text_alone, parts))


def words_of_parts(outline: str) -> list[list[str]]:
    return [words for part in PART_END.split(outline) if (words := part.split())]


def is_named_by_a_list(words: list[str]) -> bool:
    return any(shell_text.LISTED in word for word in words[:command_start(words) + 1])


def leaves_spelled_text_alone(words: list[str]) -> bool:
    start = command_start(words)
    if not all(ENV_ASSIGNMENT.match(word) or word in SHELL_KEYWORDS for word in words[:start]):
        return False
    program, given = "".join(words[start:start + 1]), words[start + 1:]
    if program and program not in LEAVES_TEXT_ALONE or (program == "git" and first_word(given[:1]) not in GIT_ONLY_KEEPS):
        return False
    return all(word == WORD_SEPARATOR_SETTING for word in words[:start] if shell_text.SPELLED in word) and \
        all(is_plain_text_for(program, before, word, given) for before, word in zip(["", *given], given) if shell_text.SPELLED in word)


def is_plain_text_for(program: str, before: str, word: str, given: list[str]) -> bool:
    if REDIRECTION.match(before):
        return False
    if program in SPLITS_AT:
        return word in (shell_text.SPELLED, SPLITS_AT[program] + shell_text.SPELLED) and SPLITS_AT[program] in (before, word[:2])
    if word.startswith("-"):
        return False
    if program == "git":
        return given[0] == "commit" and before in MESSAGE_OPTIONS
    return program in PRINTS_OR_SEARCHES and SETS_A_VARIABLE not in given


def without_exe(name: str) -> str:
    name = name.lower()
    return name[:-len(".exe")] if name.endswith(".exe") else name


@functools.lru_cache(maxsize=NAMES_KEPT)
def program_names(word: str) -> frozenset[str]:
    unescaped = word.replace("\\", "").rsplit("/", 1)[-1]
    windows_path = re.split(r"[/\\]", word)[-1]
    return frozenset({without_exe(unescaped), without_exe(windows_path)})


def is_option(word: str) -> bool:
    return len(word) > 1 and word[0] in "-+"


def skipped_options(words: list[str], position: int, valued: frozenset, windows_switches: bool = False) -> int:
    while position < len(words):
        word = words[position]
        if word == "--":
            return position + 1
        if not (is_option(word) or (windows_switches and word.startswith("/"))):
            return position
        takes_a_value = "=" not in word and (word in valued or word.lower() in valued)
        position += 2 if takes_a_value else 1
    return position


def command_start(words: list[str]) -> int:
    position = 0
    while position < len(words):
        word = words[position]
        if ENV_ASSIGNMENT.match(word) or word in SHELL_KEYWORDS:
            position += 1
        elif LONE_REDIRECTION.fullmatch(word):
            position += 2
        elif REDIRECTION.match(word):
            position += 1
        elif wrapper := next((name for name in program_names(word) if name in WRAPPER_VALUED_OPTIONS), None):
            position = skipped_options(words, position + 1, WRAPPER_VALUED_OPTIONS[wrapper],
                                       wrapper in WINDOWS_SWITCH_WRAPPERS)
            if wrapper in WRAPPERS_WITH_A_DURATION and position < len(words) and DURATION.fullmatch(words[position]):
                position += 1
            if wrapper in WRAPPERS_WITH_AN_OPERAND:
                position = skipped_options(words, position + 1, WRAPPER_VALUED_OPTIONS[wrapper])
        elif runner := next((name for name in program_names(word) if name in RUNNER_SUBCOMMANDS), None):
            subcommand, valued = RUNNER_SUBCOMMANDS[runner]
            after = skipped_options(words, position + 1, valued)
            if after >= len(words) or words[after] != subcommand:
                return position
            position = skipped_options(words, after + 1, valued)
        else:
            return position
    return position


def part_reads_outside(words: list[str]) -> bool:
    start = command_start(words)
    for _ in range(MOST_ALIAS_MARKS):
        if start >= len(words):
            return False
        if not (unmarked := words[start].lstrip(RUN_BY_AN_ALIAS)) or unmarked == words[start]:
            break
        words = [unmarked, *words[start + 1:]]
        start = command_start(words)
    else:
        return True
    programs, arguments = program_names(words[start]), words[start + 1:]
    if programs & FETCHING_PROGRAMS:
        if programs & NO_INSTALL_RUNNERS and installs_nothing(arguments):
            return False
        return not only_local_arguments(arguments)
    if "git" in programs:
        return git_reads_outside(arguments)
    if "rsync" in programs:
        return any(REMOTE_PATH in word for word in arguments)
    if programs & BARE_INSTALLERS and not first_word(arguments):
        return not only_local_arguments(arguments)
    return any(subcommand_reads_outside(program, arguments) or pair_reads_outside(program, arguments)
               or runs_a_versioned_package(program, arguments) for program in programs)


def only_local_arguments(arguments: list[str]) -> bool:
    return bool(arguments) and set(arguments) <= LOCAL_ONLY_ARGUMENTS


def installs_nothing(arguments: list[str], refusing_options: frozenset[str] = NO_INSTALL_OPTIONS) -> bool:
    refuses_installs, position = False, 0
    while position < len(arguments) and is_option(arguments[position]) and arguments[position] != END_OF_OPTIONS:
        name, has_value, value = arguments[position].partition("=")
        if name in INSTALL_OPTIONS:
            refuses_installs = False
        elif name in refusing_options:
            refuses_installs = value.lower() not in FALSE_VALUES
        elif name not in RUNNER_VALUED_OPTIONS and name not in RUNNER_FLAGS:
            return False
        position += 2 if name in RUNNER_VALUED_OPTIONS and not has_value else 1
    return refuses_installs


def subcommand_reads_outside(program: str, arguments: list[str]) -> bool:
    return first_word(arguments) in outside_subcommands(program)


def runs_a_versioned_package(program: str, arguments: list[str]) -> bool:
    if first_word(arguments) != VERSIONED_RUNNERS.get(program):
        return False
    return any(VERSION_MARK in word for word in arguments if not is_option(word))


def family_of(program: str) -> str:
    if PIP_NAME.fullmatch(program):
        return "pip"
    return "python" if PYTHON_NAME.fullmatch(program) else program


def outside_subcommands(program: str) -> frozenset[str]:
    return OUTSIDE_SUBCOMMANDS.get(family_of(program), frozenset())


def pair_reads_outside(program: str, arguments: list[str]) -> bool:
    groups = OUTSIDE_SUBCOMMAND_PAIRS.get(family_of(program), {})
    if not groups:
        return False
    words = [word for word in arguments if not is_option(word)]
    return any(group in groups and action in groups[group] for group, action in zip(words, words[1:]))


def first_word(arguments: list[str]) -> str:
    return next((word for word in arguments if not is_option(word)), "")


def git_reads_outside(arguments: list[str]) -> bool:
    position = skipped_options(arguments, 0, GIT_VALUED_OPTIONS)
    if position > len(arguments):
        return True
    if position == len(arguments):
        return False
    subcommand, rest = arguments[position], arguments[position + 1:]
    if subcommand in GIT_FETCHING_COMMANDS:
        return True
    return bool(GIT_FETCHING_WITH.get(subcommand, frozenset()) & set(rest))
